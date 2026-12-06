# ps5grab ayrı imajdan gelir: docker build --build-arg GRAB_IMAGE=altyazi-grab ...
# Verilmezse taban imaj kullanılır, ps5grab olmadan da derlenir ("ps5" kaynağı hata durumuna düşer).
ARG GRAB_IMAGE=python:3.12-slim-bookworm
FROM ${GRAB_IMAGE} AS grab

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# OCR modellerini derlemede indir (ilk açılışta beklemesin)
RUN python -c "from rapidocr import RapidOCR; RapidOCR(params={'Global.use_cls': False})"
COPY --from=grab /usr/local/bin/ /opt/grab/
RUN if [ -x /opt/grab/ps5grab ]; then mv /opt/grab/ps5grab /usr/local/bin/; fi; rm -rf /opt/grab
COPY . .
ENV ALTYAZI_DATA=/app/data PYTHONUNBUFFERED=1
EXPOSE 8090
CMD ["uvicorn", "--factory", "main:create_app", "--host", "0.0.0.0", "--port", "8090", "--no-proxy-headers"]
