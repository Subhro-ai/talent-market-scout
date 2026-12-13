FROM python:3.13-slim

RUN useradd -m -u 1000 user
USER user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user . .

ENV PORT=8000
EXPOSE 8000
CMD python -m uvicorn app:app --host 0.0.0.0 --port $PORT
