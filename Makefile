SHELL := /usr/bin/bash
ROOT  := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COMPOSE := docker compose --env-file $(ROOT)/.env
STACKS := $(shell find core modules apps -name docker-compose.yml -printf '%h\n' 2>/dev/null | sort)
STACK ?= core/nextcloud
CORE_STACKS := core/nextcloud core/immich core/memos modules/kavita

.PHONY: bootstrap validate check-core up down ps logs pull restart test

bootstrap:
	@test -f .env || cp .env.example .env
	@chmod 600 .env
	@echo "edit .env, then run make validate"

check-core:
	@test -f $(ROOT)/.env || (echo "ERROR: missing $(ROOT)/.env" >&2; exit 1)
	@for d in $(CORE_STACKS); do \
	  test -f $(ROOT)/$$d/docker-compose.yml || (echo "ERROR: missing $$d/docker-compose.yml" >&2; exit 1); \
	done
	@test -n "$(STACKS)" || (echo "ERROR: no Compose stacks found" >&2; exit 1)

validate: check-core
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml config >/dev/null; \
	done
	@echo "all compose files valid"

up:
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> up $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml up -d --remove-orphans; \
	done

down:
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> stop $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml stop; \
	done

restart:
	$(COMPOSE) -f $(STACK)/docker-compose.yml restart

test:
	.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v

pull:
	@set -e; \
	for d in $(STACKS); do \
	  echo "==> pull $$d"; \
	  $(COMPOSE) -f $$d/docker-compose.yml pull; \
	done

ps:
	docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

logs:
	$(COMPOSE) -f $(STACK)/docker-compose.yml logs -f --tail=100
