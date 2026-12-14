FROM python:3.14-slim

WORKDIR /app

COPY requirements.txt requirements.txt

RUN pip3 install -r requirements.txt

COPY . .

CMD py run.py --host=0.0.0.0 --reload