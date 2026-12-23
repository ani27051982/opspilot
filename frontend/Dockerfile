# Author: Animesh Kumar Dubey
FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# The web server answers /config.js itself.
RUN npm run build && rm dist/config.js

# The slim image has nginx and little else, so there is less in it that can have a weakness.
FROM nginxinc/nginx-unprivileged:1.31-alpine-slim
USER root
RUN apk upgrade --no-cache
USER 101
# Where the browser finds the sign-in service.
ENV OIDC_URL=http://localhost:8084 OIDC_REALM=opspilot OIDC_CLIENT_ID=opspilot-console
COPY nginx/console.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/health || exit 1
