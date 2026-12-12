FROM php:7.4.33-apache-bullseye@sha256:c9d7e608f73832673479770d66aacc8100011ec751d1905ff63fae3fe2e0ca6d

RUN sed -i -e 's|http://deb.debian.org/debian-security|[check-valid-until=no] https://archive.debian.org/debian-security|' \
           -e 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends libfreetype6-dev libjpeg62-turbo-dev libpng-dev libzip-dev python3 \
 && docker-php-ext-configure gd --with-freetype --with-jpeg \
 && docker-php-ext-install -j2 gd mysqli zip \
 && a2enmod headers rewrite proxy proxy_http \
 && rm -rf /var/lib/apt/lists/*

ENTRYPOINT []
