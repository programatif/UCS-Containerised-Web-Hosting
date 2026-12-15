FROM python:3.12-slim

# app.py calls "docker stack deploy". Copying the CLI binary is much smaller
# than installing Docker.
COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY templates/ ./templates/

ENV PYTHONUNBUFFERED=1
EXPOSE 5000
#this part ai told me how to set up the uvicorn server to run the app.py file and listen on all network interfaces (
# 0.0.0.0 is inside the container only. "docker run -p 127.0.0.1:5000:5000"
# keeps the API private to the VM.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "2"]
