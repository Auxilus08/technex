FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN if [ -f package-lock.json ]; then npm ci --ignore-scripts; else npm install --ignore-scripts; fi
COPY . ./
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
RUN printf '%s\n' 'ok' > /usr/share/nginx/html/healthz
HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD wget --spider --quiet http://127.0.0.1/healthz || exit 1
EXPOSE 80
