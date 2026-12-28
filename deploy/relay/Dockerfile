# The relay between phones and computers. Build it from the top folder of the repository:
#   docker build -f deploy/relay/Dockerfile -t wright-relay .
FROM python:3.12-slim
COPY pyproject.toml README.md LICENSE /wright/
COPY src /wright/src
RUN pip install --no-cache-dir /wright && rm -r /wright && useradd --create-home relay
USER relay
EXPOSE 8790
CMD ["wright", "relay", "--host", "0.0.0.0", "--port", "8790"]
