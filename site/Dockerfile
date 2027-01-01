# Builds the site with Node, then serves only the finished HTML files with nginx.
# Node is needed in the build stage only; the running container is ~20 MB.
FROM node:22-alpine AS build
WORKDIR /site
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# false = noindex on every page; production passes true (deploy/prod/compose.yml).
ARG SITE_INDEXABLE=false
ENV SITE_INDEXABLE=$SITE_INDEXABLE
RUN npm run build

FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /site/dist /usr/share/nginx/html
