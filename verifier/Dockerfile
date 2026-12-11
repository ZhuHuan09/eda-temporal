FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir skidl==2.2.0 networkx==3.4.2 PyYAML==6.0.3 numpy==2.2.6 pandas==2.3.3 openai==2.8.1
COPY upstream /opt/upstream
RUN python /opt/upstream/scripts/make_workspace.py --suite pcbbench --out /opt/workspace
COPY runner.py gate.py task_gate_v2.py tasks.json component.json /opt/acceptance/
WORKDIR /opt/workspace/task
ENTRYPOINT ["python", "/opt/acceptance/runner.py"]
