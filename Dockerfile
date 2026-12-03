FROM python:3.12-slim

# Not as root: the app sees only /app and the mounted /data.
RUN useradd --uid 1000 --create-home ai-ai
WORKDIR /app
COPY conversation.py server.py nl.py favourites.json ./
COPY web ./web

ENV DATA=/data PYTHONUNBUFFERED=1
USER ai-ai
EXPOSE 8000
CMD ["python3", "server.py"]
