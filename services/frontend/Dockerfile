# Frontend Dockerfile — React build + hardened NGINX runtime, non-root
FROM node:20-alpine AS builder
WORKDIR /build
COPY src/package*.json ./
RUN npm install
COPY src/ .
COPY .gemini/skills ./src/skills
RUN npm run build

FROM nginx:1.25-alpine AS runtime
ARG VERSION=1.0.0 BUILD_DATE GIT_COMMIT
LABEL org.opencontainers.image.title="Frontend" \
      org.opencontainers.image.version="${VERSION}"
# Run NGINX as non-root (uid 101 = nginx user in alpine image)
RUN sed -i 's/listen\s*80/listen 8080/g' /etc/nginx/conf.d/default.conf && \
    chown -R nginx:nginx /var/cache/nginx /var/run /var/log/nginx && \
    chmod -R 755 /var/cache/nginx
COPY --from=builder /build/build /usr/share/nginx/html
COPY nginx.conf /etc/nginx/nginx.conf
USER nginx
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget -qO- http://localhost:8080/health || exit 1
CMD ["nginx", "-g", "daemon off;"]
