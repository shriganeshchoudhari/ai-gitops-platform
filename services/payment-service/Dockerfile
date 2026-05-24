# Payment Service Dockerfile — multi-stage Node.js, non-root
FROM node:20-alpine AS builder
WORKDIR /build
COPY src/package*.json ./
RUN npm ci --only=production && npm cache clean --force

FROM node:20-alpine AS runtime
ARG VERSION=1.0.0 BUILD_DATE GIT_COMMIT
LABEL org.opencontainers.image.title="Payment Service" \
      org.opencontainers.image.version="${VERSION}"
RUN addgroup -S payment --gid 10001 && adduser -S payment -G payment --uid 10001
WORKDIR /app
COPY --from=builder /build/node_modules ./node_modules
COPY src/ .
RUN chown -R payment:payment /app
USER payment
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget -qO- http://localhost:3000/health/ready || exit 1
CMD ["node", "index.js"]
