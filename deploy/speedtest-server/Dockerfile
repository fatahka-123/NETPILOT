FROM python:3.13-slim
WORKDIR /app
COPY server.py .
RUN useradd -r speed
USER speed
EXPOSE 8080
CMD ["python", "-u", "server.py"]
