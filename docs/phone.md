# Use Wright from a phone

[User guide](README.md) · [简体中文](zh-CN/phone.md)

See your conversations, send messages and answer approvals from a phone, while Wright works on your computer.

Phone and computer meet at a relay: a small server of your own. Your computer calls the relay, so nothing on your computer is open to the internet. What the two say is encrypted between them.

## Set up the relay

You need a server that is always on, and a domain that points to it. With Docker:

```bash
git clone https://github.com/lffzdd/wright && cd wright/deploy/relay
cp .env.example .env    # enter the domain and a password of your choice
docker compose up -d --build
```

Caddy gets the https certificate by itself. Without Docker, install Wright on the server, run `WRIGHT_RELAY_PASSWORD=… wright relay`, and put any https proxy that passes WebSockets in front of port 8790.

The relay stores nothing. Several computers can share one.

## Pair a phone

1. On the computer, open **Settings → General → Phone**. Enter the address and password of the relay and turn on **Use from a phone**.
2. Click **Pair a phone** and scan the code with the phone's camera.

A code works once, within 10 minutes. In a terminal:

```bash
WRIGHT_RELAY_PASSWORD=… wright remote on https://wright.example.com
wright remote pair
```

Turning it on also starts the [background console](background.md), so the phone still finds your computer after you close the window. The computer has to be awake.

## Notifications

A phone can tell you when the agent needs an answer or is done. Open the page's settings button on the phone and turn on **Notifications**.

An iPhone shows them only for a page on the home screen. The same place prepares that: tap **Add to home screen** and follow the steps. The page on the home screen then takes the place of the one in Safari.

Nothing is sent while the page is open on that phone. The text is encrypted for the phone; Apple's, Google's or Mozilla's push service sees only that something was sent.

## What a phone can do

A paired phone works with your conversations as the web console does: it sends messages, answers approvals, and changes the model or the permission mode. **It can make the agent do anything on your computer**, so pair only phones that are yours.

Only on the computer: terminals, settings, API keys, plugins, memory and skills, adding projects, and trusting what a project brings along.

## Remove a phone

**Settings → General → Phone → Unpair**, or `wright remote remove NAME`. The phone is disconnected within a second or two. If you lose a phone, do this first.

`wright remote status` lists the paired phones; `wright remote off` turns access off and keeps them.

## Whom you trust

The relay cannot read or change what passes through. It does see which computer and which network addresses connect, when, and how much they send.

It also serves the page the phone opens. Whoever controls the relay could serve a changed page that gives conversations away. Use a relay of your own, or of someone you trust with your computer.

## If it does not connect

| The phone says | What to do |
|---|---|
| Your computer is not reachable | Wake the computer, and check `wright remote status` there |
| This phone is not paired | It was removed, or the browser's data was cleared: pair it again |
| This code no longer works | Make a new code |
| This page does not work here | The address has to start with https, and the browser has to be recent: iOS 17 or later |
