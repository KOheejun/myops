FROM python:3.12-slim
WORKDIR /app
COPY myops ./myops
COPY demo ./demo
COPY eval ./eval
RUN useradd -m app && chown app /app
USER app
ENV PYTHONUTF8=1 PORT=8780
EXPOSE 8780
CMD ["python", "-m", "myops.app", "serve", "--demo", "--public"]
