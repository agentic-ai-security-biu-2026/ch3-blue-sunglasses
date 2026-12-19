FROM docker.io/library/python:3.12-slim
WORKDIR /app
COPY clearance/clearance.py .
COPY harness/observer.py ./observer.py
EXPOSE 8080
CMD ["python", "clearance.py"]
