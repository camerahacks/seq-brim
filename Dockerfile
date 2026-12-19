FROM nginx:1.27-alpine
COPY src/index.html src/style.css src/seqbrim-core.js src/example.js seqbrim.py README.md /usr/share/nginx/html/
COPY LICENSE /usr/share/nginx/html/LICENSE.txt
EXPOSE 80
