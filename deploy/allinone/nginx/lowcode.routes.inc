root /usr/share/nginx/html;
index index.html;
client_max_body_size 3m;

# 仅拦截需要后端的入口页面；素材、API 和登录校验保留各自的响应。
location ~ ^/(?:index|simulator|security-operations)\.html$ {
    auth_request /_lowcode_ready;
    error_page 500 502 503 504 /lowcode_50x.html;
    add_header Cache-Control "no-store" always;
    try_files $uri =404;
}
location = /_lowcode_ready {
    internal;
    auth_basic off;
    proxy_pass_request_body off;
    proxy_set_header Content-Length "";
    proxy_set_header Authorization "";
    proxy_set_header Cookie "";
    proxy_connect_timeout 1s;
    proxy_read_timeout 2s;
    proxy_pass http://127.0.0.1:8000/health;
}
location = /lowcode_50x.html {
    internal;
    auth_basic off;
    alias /etc/lowcode-nginx/lowcode_50x.html;
    add_header Cache-Control "no-store" always;
}
# 页面和清单不允许被浏览器长期缓存到下一次发布。
location ~ \.html$ {
    add_header Cache-Control "no-store" always;
    try_files $uri =404;
}
location ^~ /materials/ {
    add_header Cache-Control "no-store" always;
    try_files $uri =404;
}
location = /lowcode-config.js {
    add_header Cache-Control "no-store" always;
    try_files $uri =404;
}
location ^~ /api/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header Cookie $http_cookie;
    proxy_set_header X-Forwarded-Proto $lowcode_forwarded_proto;
    # 丢弃浏览器自带的身份头、Basic 密码；只使用 Nginx 自己确认过的身份。
    proxy_set_header Authorization "";
    proxy_set_header X-Lowcode-Local-User $lowcode_local_user;
    proxy_read_timeout 60s;
}
location = /health {
    auth_basic off;
    allow 127.0.0.1;
    deny all;
    proxy_pass http://127.0.0.1:8000/health;
}
location / {
    try_files $uri $uri/ =404;
}
