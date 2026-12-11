# Một Dockerfile cho mọi service Python; build arg SERVICE chọn service nào.
FROM python:3.12-slim
ARG SERVICE

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv
COPY services/${SERVICE}/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/common ./common
COPY services/${SERVICE}/app ./app

# Không chạy bằng root. Key và mật khẩu không nằm trong image.
RUN useradd --create-home --uid 10001 service
USER service

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=2s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# Một worker: cache nằm trong bộ nhớ của process. Cần chịu tải thì chạy thêm container.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
