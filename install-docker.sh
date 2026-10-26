#!/usr/bin/env bash

# 在 Ubuntu 上安装 Docker Engine、Buildx 和 Docker Compose v2。
# 使用方式：bash install-docker.sh

set -Eeuo pipefail

PROXY_URL="${DOCKER_PROXY_URL:-http://127.0.0.1:7898}"

if [[ ! "${PROXY_URL}" =~ ^https?://[^[:space:]\"\\]+$ ]]; then
    echo "DOCKER_PROXY_URL 不是有效的 HTTP/HTTPS 代理地址：${PROXY_URL}" >&2
    exit 1
fi

if [[ ! -r /etc/os-release ]]; then
    echo "无法读取 /etc/os-release，脚本只支持 Ubuntu。" >&2
    exit 1
fi

# shellcheck disable=SC1091
source /etc/os-release

if [[ "${ID:-}" != "ubuntu" ]]; then
    echo "当前系统是 ${PRETTY_NAME:-未知系统}，脚本只支持 Ubuntu。" >&2
    exit 1
fi

if [[ -z "${VERSION_CODENAME:-}" ]]; then
    echo "无法识别 Ubuntu 版本代号。" >&2
    exit 1
fi

if [[ "${EUID}" -eq 0 ]]; then
    SUDO=()
    TARGET_USER="${SUDO_USER:-root}"
else
    if ! command -v sudo >/dev/null 2>&1; then
        echo "当前用户不是 root，且没有安装 sudo。" >&2
        exit 1
    fi
    SUDO=(sudo)
    TARGET_USER="$(id -un)"

    # 提前请求并缓存 sudo 密码，避免安装过程中反复询问。
    sudo -v
fi

for command_name in apt-get dpkg curl; do
    if ! command -v "${command_name}" >/dev/null 2>&1; then
        echo "缺少安装 Docker 所需的基础命令：${command_name}" >&2
        exit 1
    fi
done

if ! curl --proxy "${PROXY_URL}" --fail --silent --show-error --head \
    --max-time 10 "https://download.docker.com/linux/ubuntu/gpg" >/dev/null; then
    echo "代理 ${PROXY_URL} 无法访问 Docker 官方源。" >&2
    echo "请先启动代理，或通过 DOCKER_PROXY_URL 指定其他代理地址。" >&2
    exit 1
fi

ARCH="$(dpkg --print-architecture)"
KEYRING_DIR="/etc/apt/keyrings"
DOCKER_KEY="${KEYRING_DIR}/docker.asc"
DOCKER_SOURCE="/etc/apt/sources.list.d/docker.list"
APT_PROXY_CONF="/etc/apt/apt.conf.d/99docker-proxy"
DOCKER_PROXY_DIR="/etc/systemd/system/docker.service.d"
DOCKER_PROXY_CONF="${DOCKER_PROXY_DIR}/http-proxy.conf"

echo "准备安装 Docker：Ubuntu ${VERSION_CODENAME}，架构 ${ARCH}"

# 让 apt 及其 HTTPS 请求统一经过代理，否则无法读取 Docker 官方源。
printf '%s\n' \
    "Acquire::http::Proxy \"${PROXY_URL}\";" \
    "Acquire::https::Proxy \"${PROXY_URL}\";" \
    | "${SUDO[@]}" tee "${APT_PROXY_CONF}" >/dev/null
"${SUDO[@]}" chmod 600 "${APT_PROXY_CONF}"

# 为 Docker daemon 配置独立的 HTTP(S) 代理。daemon 拉取镜像时不会继承
# 当前登录 shell 的代理环境变量，因此必须写入 systemd 配置。
"${SUDO[@]}" install -m 0755 -d "${DOCKER_PROXY_DIR}"
printf '%s\n' \
    "[Service]" \
    "Environment=\"HTTP_PROXY=${PROXY_URL}\"" \
    "Environment=\"HTTPS_PROXY=${PROXY_URL}\"" \
    "Environment=\"NO_PROXY=localhost,127.0.0.1,::1\"" \
    | "${SUDO[@]}" tee "${DOCKER_PROXY_CONF}" >/dev/null
"${SUDO[@]}" chmod 600 "${DOCKER_PROXY_CONF}"

"${SUDO[@]}" apt-get update

# 安装 HTTPS 下载和密钥管理需要的基础包。
"${SUDO[@]}" apt-get install -y ca-certificates curl

# 创建 Docker 官方软件源的 GPG 密钥目录，效果与 mkdir -p 相同。
"${SUDO[@]}" install -m 0755 -d "${KEYRING_DIR}"

# 下载 Docker 官方的包签名公钥，用于让 apt 验证软件包来源。
"${SUDO[@]}" curl -fsSL \
    "https://download.docker.com/linux/ubuntu/gpg" \
    -o "${DOCKER_KEY}"
"${SUDO[@]}" chmod a+r "${DOCKER_KEY}"

# 添加 Docker 官方 apt 软件源，避免依赖版本过旧的内置软件包。
printf '%s\n' \
    "deb [arch=${ARCH} signed-by=${DOCKER_KEY}] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    | "${SUDO[@]}" tee "${DOCKER_SOURCE}" >/dev/null

"${SUDO[@]}" apt-get update

# 安装 Docker 引擎、命令行、运行时、Buildx 和 Compose v2。
"${SUDO[@]}" apt-get install -y \
    docker-ce \
    docker-ce-cli \
    containerd.io \
    docker-buildx-plugin \
    docker-compose-plugin

# 让 systemd 重新读取代理配置，设置 Docker 开机启动并重启 daemon。
"${SUDO[@]}" systemctl daemon-reload
"${SUDO[@]}" systemctl enable --now docker
"${SUDO[@]}" systemctl restart docker

# 将当前普通用户加入 docker 组，后续无需每条 docker 命令都加 sudo。
if [[ "${TARGET_USER}" != "root" ]]; then
    "${SUDO[@]}" usermod -aG docker "${TARGET_USER}"
fi

# 冒烟测试使用 sudo，因此不依赖当前终端是否已经刷新用户组。
"${SUDO[@]}" docker --version
"${SUDO[@]}" docker compose version
"${SUDO[@]}" docker run --rm hello-world

echo
echo "Docker 安装与冒烟测试完成。"
if [[ "${TARGET_USER}" != "root" ]]; then
    echo "当前终端还没有加载新的 docker 用户组。"
    echo "请退出并重新登录，或在当前终端执行：newgrp docker"
fi
