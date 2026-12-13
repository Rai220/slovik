FROM docker.io/library/python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TRAINER_DATA=/srv/slovik
WORKDIR /app
COPY requirements.txt /app/
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt \
 && useradd --system --uid 13007 --create-home slovik \
 && install -d -o slovik -g slovik -m 0700 /srv/slovik
COPY manage.py /app/
COPY trainer /app/trainer
USER 13007
EXPOSE 8080
CMD ["sh","-ec","umask 077; python manage.py migrate --no-input; python manage.py init_push; exec gunicorn trainer.wsgi:application --bind 0.0.0.0:8080 --workers 1 --threads 4 --timeout 60 --error-logfile -"]
