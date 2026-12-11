FROM nginx:1.27-alpine
COPY nginx.conf protected.conf /etc/nginx/
COPY frontend /usr/share/nginx/html
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --start-interval=2s --retries=3 \
    CMD wget -qO- http://127.0.0.1/api/health || exit 1
