#!/bin/sh
set -eu
cd "$(dirname "$0")"
xcrun swiftc -O news_search.swift -o news_search
