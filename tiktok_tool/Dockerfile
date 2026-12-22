FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir yt-dlp pillow pillow-heif
COPY server.py index.html ./
ENV HOST=0.0.0.0 PORT=8000
EXPOSE 8000
CMD ["python3", "-I", "server.py", "--no-open"]
