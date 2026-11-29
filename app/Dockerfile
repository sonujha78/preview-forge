FROM python:3.12-slim AS build
WORKDIR /w
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
ARG GIT_SHA=dev
ENV GIT_SHA=$GIT_SHA PYTHONUNBUFFERED=1
RUN useradd --system --no-create-home appuser
WORKDIR /srv
COPY --from=build /install /usr/local
COPY app.py migrate.py seed.py ./
COPY migrations ./migrations
USER appuser
EXPOSE 8080
CMD ["gunicorn", "-w", "2", "-b", "0.0.0.0:8080", "app:app"]
