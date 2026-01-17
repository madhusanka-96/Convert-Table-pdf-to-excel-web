# Base image
FROM python:3.11-slim

# Java install කරන්න (tabula-py ට)
RUN apt-get update && \
    apt-get install -y openjdk-17-jre-headless && \
    rm -rf /var/lib/apt/lists/*

# Work folder
WORKDIR /app

# Python libs
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Project files
COPY . .

# Render / Docker use කරන PORT env variable
ENV PORT=10000

# Flask app run කරන්න gunicorn use කරන command
CMD gunicorn -b 0.0.0.0:$PORT app:app