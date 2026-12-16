FROM node:24-slim AS css
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY styles ./styles
COPY app ./app
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --system app
COPY app ./app
COPY --from=css /build/app/static/app.css ./app/static/app.css
USER app
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT --no-server-header --no-access-log"]
