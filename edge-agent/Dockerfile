FROM python:3.13-slim
WORKDIR /agent
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY agent.py snmp.py clirun.py ./
USER nobody
CMD ["python", "agent.py"]
