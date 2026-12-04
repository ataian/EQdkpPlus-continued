FROM php:8.3-apache-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libfreetype6-dev libjpeg62-turbo-dev libonig-dev libpng-dev libxml2-dev libzip-dev \
      mariadb-client python3 \
 && docker-php-ext-configure gd --with-freetype --with-jpeg \
 && docker-php-ext-install -j2 gd mbstring mysqli simplexml zip \
 && a2enmod headers rewrite \
 && rm -rf /var/lib/apt/lists/*

ENTRYPOINT []
