FROM nginx:1.27-alpine
COPY src/index.html src/seqbrim-core.js src/example.js seqbrim.py README.md /usr/share/nginx/html/
COPY src/styles/brand.css src/styles/style.css /usr/share/nginx/html/styles/
COPY src/img/dphacks-logo.png src/img/favicon-32.png src/img/apple-touch-icon.png src/img/kofi6.png /usr/share/nginx/html/img/
COPY LICENSE /usr/share/nginx/html/LICENSE.txt
EXPOSE 80
