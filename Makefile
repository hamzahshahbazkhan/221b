SHELL := /usr/bin/bash
ROOT  := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
PYTHON ?= $(ROOT)/.venv/bin/python
COMPOSE := docker compose --env-file $(ROOT)/.env
MANIFEST := $(ROOT)/deploy/manifest.yaml
STACKS := $(shell $(PYTHON) $(ROOT)/scripts/manifest.py paths 2>/dev/null)
ifeq ($(strip $(STACKS)),)
STACKS := $(shell find core modules apps -name docker-compose.yml -printf '%h\n' 2>/dev/null | sort)
endif
STACK ?= core/nextcloud
CORE_STACKS := core/nextcloud core/immich core/memos modules/kavita

.DEFAULT_GOAL := help
.PHONY: help bootstrap doctor validate check-core network wait-tailscale up repair down ps logs pull restart restart-all health disk test

help:
	@printf '%s\n' \
	  '221B homelab' \
	  '' \
	  '  make bootstrap    Create .env, data directories, network, venv, dependencies' \
	  '  make doctor       Run host and secret preflight checks' \
	  '  make validate     Validate the manifest and every Compose file' \
	  '  make up           Start every manifest stack' \
	  '  make repair       Recreate every stack after a network change' \
	  '  make down         Stop every manifest stack' \
	  '  make restart-all  Restart every manifest stack' \
	  '  make restart STACK=core/memos  Restart one stack' \
	  '  make health       Check manifest HTTP health endpoints' \
	  '  make disk         Show disk, journal, Docker, and data usage' \
	  '  make ps           Show running containers' \
	  '  make logs STACK=modules/local_ai  Follow one stack log' \
	  '  make pull         Pull all images' \
	  '  make test         Run unit tests'

bootstrap:
	@bash $(ROOT)/scripts/bootstrap.sh

doctor:
	@bash $(ROOT)/scripts/preflight.sh

check-core:
	@test -f $(ROOT)/.env || (echo "ERROR: missing $(ROOT)/.env; run make bootstrap" >&2; exit 1)
	@test -f $(MANIFEST) || (echo "ERROR: missing $(MANIFEST)" >&2; exit 1)
	@for d in $(CORE_STACKS); do \
	  test -f $(ROOT)/$$d/docker-compose.yml || (echo "ERROR: missing $$d/docker-compose.yml" >&2; exit 1); \
	done
	@test -n "$(STACKS)" || (echo "ERROR: no Compose stacks found" >&2; exit 1)

validate: check-core
	@$(PYTHON) $(ROOT)/scripts/manifest.py validate
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml config >/dev/null; \
	done
	@echo "all compose files valid"

network:
	@docker network inspect 221b-net >/dev/null 2>&1 || docker network create 221b-net

wait-tailscale:
	@bash $(ROOT)/scripts/wait-tailscale.sh

up: check-core network wait-tailscale
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> up $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml up -d --remove-orphans; \
	done

repair: check-core network wait-tailscale
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> recreate $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml up -d --force-recreate --remove-orphans; \
	done

down: check-core
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> stop $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml stop; \
	done

restart: check-core
	$(COMPOSE) -f $(STACK)/docker-compose.yml restart

restart-all: check-core
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> restart $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml restart; \
	done

health: check-core
	@$(PYTHON) $(ROOT)/scripts/health.py

disk:
	@bash $(ROOT)/scripts/disk-report.sh

test:
	@bash tests/test_221b.sh
	@$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

pull: check-core
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> pull $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml pull; \
	done

ps:
	@docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

logs: check-core
	$(COMPOSE) -f $(STACK)/docker-compose.yml logs -f --tail=100
