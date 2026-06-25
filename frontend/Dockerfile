# Stage 1 — build static assets
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci
COPY . .
RUN npm run build

# Stage 2 — serve via nginx with runtime env injection
FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
# The official nginx entrypoint runs /docker-entrypoint.d/*.sh before starting,
# so this writes env.js (API/WS URLs) from container env at every start.
COPY render-env.sh /docker-entrypoint.d/40-render-env.sh
RUN chmod +x /docker-entrypoint.d/40-render-env.sh
EXPOSE 80
