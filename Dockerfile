FROM python:3.12-slim
WORKDIR /app
COPY app.py .
COPY assets ./assets
ENV PORT=8000
EXPOSE 8000
CMD ["python3","app.py"]
