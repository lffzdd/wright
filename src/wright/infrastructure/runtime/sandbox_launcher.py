"""Linux sandbox entry: bridge the egress proxy, confine, then start the shell.

Runs inside Bubblewrap's private network namespace, where only ``lo``
exists. It is copied into the command's scratch directory and started with
the trusted interpreter, so it imports nothing from Wright:

    python -I -S launcher.py [ended=FD] [PORT SOCKET FILTER [SERVED=FD | REACHED ...]] -- /bin/bash ...

1. listen on 127.0.0.1:PORT inside the namespace;
2. fork a forwarder that relays each connection to the host proxy's Unix
   SOCKET. The forwarder is non-dumpable and dies with the shell. FD is a
   socket listening on the host's loopback; the forwarder passes what arrives
   there to the command's own server on port SERVED in the namespace.
   REACHED is a port of the host, served by another command of the session:
   the forwarder listens on it here and asks the proxy for a tunnel;
3. install the seccomp FILTER on this process (new sockets: AF_INET and
   AF_INET6 only, which here reach only ``lo``; no ptrace, no
   process_vm_*, no io_uring) and exec the command.

Without PORT the command is offline, and Bubblewrap has installed the filter.

Bubblewrap ends every process of the namespace together with the one it
started. With ``ended=FD`` that is therefore not the shell but a process that
waits for the shell and for all it leaves running, as ``server &`` does. FD, a
pipe that the command never gets, tells the exit code of the shell at once.

Any setup failure exits before the command runs.
"""

import ctypes
import os
import select
import signal
import socket
import sys
import threading

PR_SET_PDEATHSIG = 1
PR_SET_DUMPABLE = 4
PR_SET_NAME = 15
PR_SET_SECCOMP = 22
PR_SET_CHILD_SUBREAPER = 36
PR_SET_NO_NEW_PRIVS = 38
SECCOMP_MODE_FILTER = 2


def _to_proxy(socket_path):
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        upstream.connect(socket_path)
        return upstream
    except OSError:
        upstream.close()
        raise


def _to_host(target):
    socket_path, port = target
    upstream = _to_proxy(socket_path)
    try:
        upstream.sendall(f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        answer = b""
        # One byte at a time: what follows the headers belongs to the client.
        while not answer.endswith(b"\r\n\r\n"):
            byte = upstream.recv(1)
            if not byte or len(answer) > 65536:
                raise OSError("the proxy hung up")
            answer += byte
        if answer.split(b" ", 2)[1:2] != [b"200"]:
            raise OSError("the proxy refused")
        return upstream
    except OSError:
        upstream.close()
        raise


def _listen(port):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    listener.listen(64)
    return listener


def _to_server(port):
    try:
        return socket.create_connection(("127.0.0.1", port))
    except OSError:
        return socket.create_connection(("::1", port))


def _relay(client, connect, target):
    try:
        upstream = connect(target)
    except OSError:
        client.close()
        return
    try:
        pair = [client, upstream]
        while True:
            readable, _, broken = select.select(pair, [], pair)
            if broken:
                return
            for source in readable:
                data = source.recv(65536)
                if not data:
                    return
                (upstream if source is client else client).sendall(data)
    except OSError:
        return
    finally:
        for sock in (client, upstream):
            try:
                sock.close()
            except OSError:
                pass


def _forward(listener, connect, target):
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        threading.Thread(target=_relay, args=(client, connect, target), daemon=True).start()


def _fail(message):
    os.write(2, f"wright sandbox: {message}\n".encode())
    os._exit(126)


def _quiet():
    null = os.open(os.devnull, os.O_RDWR)
    for descriptor in (0, 1, 2):
        os.dup2(null, descriptor)


def _exec(command):
    # Python ignores these two, and a program started by it would too: ``yes | head`` then complains.
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(number, signal.SIG_DFL)
    try:
        os.execv(command[0], command)
    except OSError as error:
        _fail(f"could not start {command[0]}: {error}")


def _exit_code(status):
    code = os.waitstatus_to_exitcode(status)
    return code if code >= 0 else 128 - code


def _stand_aside(libc):
    """Out of the way of the command's own ``pkill`` and closed to its debuggers."""
    name = ctypes.create_string_buffer(b"wright-sandbox")
    libc.prctl(PR_SET_NAME, ctypes.addressof(name), 0, 0, 0)
    libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, signal.SIG_IGN)


def _watch(libc, command, ended, confine):
    """Run the command and stay until nothing that it started is left."""
    watcher = os.fork()
    if watcher:
        os.close(ended)
        _stand_aside(libc)
        _quiet()
        os._exit(_exit_code(os.waitpid(watcher, 0)[1]))
    # What loses its parent becomes a child of this process. The relay is not: it belongs to the one above.
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        _fail("could not adopt the processes of the command")
    confine()
    shell = os.fork()
    if shell == 0:
        os.close(ended)
        _exec(command)
    _stand_aside(libc)
    _quiet()
    code = 126
    while True:
        try:
            pid, status = os.wait()
        except ChildProcessError:
            os._exit(code)
        if pid == shell:
            code = _exit_code(status)
            os.write(ended, b"%d" % code)
            os.close(ended)


def main(argv):
    if "--" not in argv:
        _fail("launcher usage error")
    separator = argv.index("--")
    options, command = argv[:separator], argv[separator + 1:]
    ended = int(options.pop(0).partition("=")[2]) if options and options[0].startswith("ended=") else None
    libc = ctypes.CDLL(None, use_errno=True)
    # prctl takes unsigned long arguments; untyped ints could carry garbage
    # high bits, which the kernel rejects for PR_SET_NO_NEW_PRIVS.
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libc.prctl.restype = ctypes.c_int
    confine = _bridge(libc, options, ended) if options else lambda: None
    if ended is not None:
        _watch(libc, command, ended, confine)
    confine()
    _exec(command)


def _bridge(libc, options, ended):
    """Start the relay. Returns what installs the filter on the calling process."""
    port, socket_path, filter_path = int(options[0]), options[1], options[2]
    served = [tuple(int(part) for part in item.split("=")) for item in options[3:] if "=" in item]
    reached = [int(item) for item in options[3:] if "=" not in item]
    with open(filter_path, "rb") as handle:
        program = handle.read()
    if not program or len(program) % 8:
        _fail("invalid seccomp program")
    listener = _listen(port)
    others = [(number, _listen(number)) for number in reached]
    parent = os.getpid()
    child = os.fork()
    if child == 0:
        try:
            libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
            libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
            if os.getppid() != parent:
                os._exit(0)
            _quiet()
            if ended is not None:
                os.close(ended)
            for number, descriptor in served:
                server = socket.socket(fileno=descriptor)
                threading.Thread(target=_forward, args=(server, _to_server, number), daemon=True).start()
            for number, other in others:
                threading.Thread(target=_forward, args=(other, _to_host, (socket_path, number)), daemon=True).start()
            _forward(listener, _to_proxy, socket_path)
        finally:
            os._exit(0)
    for opened in (listener, *(other for _, other in others)):
        opened.close()
    for _, descriptor in served:
        os.close(descriptor)
    buffer = ctypes.create_string_buffer(program)

    class SockFprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    fprog = SockFprog(len(program) // 8, ctypes.cast(buffer, ctypes.c_void_p))

    def confine():
        if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            _fail("could not set no_new_privs")
        if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.addressof(fprog), 0, 0) != 0:
            _fail(f"could not install seccomp filter (errno {ctypes.get_errno()})")

    return confine


if __name__ == "__main__":
    main(sys.argv[1:])
