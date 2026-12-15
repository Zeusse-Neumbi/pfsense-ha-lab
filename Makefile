.PHONY: help check check-i18n check-xml check-hygiene check-evidence check-scripts check-python experiments inventory

help: ## Show available targets (offline only in scaffold phase)
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

check: check-i18n check-xml check-hygiene check-evidence check-scripts check-python ## Run all offline repository checks (no downloads)
	@echo "check: OK"

check-i18n: ## Verify every EN document has its FR twin and vice versa
	python3 tools/check_i18n.py

check-xml: ## Parse KVM domain XML templates for well-formedness
	python3 tools/check_repo.py

check-hygiene: ## Fail on tracked secrets/configs/images/captures; require results/raw
	python3 tools/check_hygiene.py

check-evidence: ## Validate every results/raw run against metadata.schema.json
	python3 tools/check_evidence.py

check-scripts: ## bash -n + shellcheck (required, e.g. apt install shellcheck) on shell scripts
	@command -v shellcheck >/dev/null 2>&1 || { echo "check-scripts: shellcheck is required (sudo apt install shellcheck)"; exit 1; }
	@scripts=$$(find harness infra -name '*.sh' -type f | sort); \
	for s in $$scripts; do echo "bash -n $$s"; bash -n "$$s" || exit 1; done; \
	for s in $$scripts; do echo "shellcheck $$s"; shellcheck "$$s" || exit 1; done; \
	echo "check-scripts: OK ($$(printf '%s\n' "$$scripts" | wc -l) scripts)"

check-python: ## Ruff (when available; CI installs it) + Python check test-suite
	@if command -v ruff >/dev/null 2>&1; then ruff check tools; else echo "check-python: ruff not found, skipping (pip install ruff)"; fi
	python3 -m unittest discover -s tools/tests -v

experiments: ## List experiment protocols E01-E08
	@ls -d experiments/E0* | sort

inventory: ## Print read-only host facts (no installs, no downloads)
	@echo "== CPU / RAM =="; nproc; free -h
	@echo "== Disk =="; df -h .
	@echo "== KVM =="; ls -l /dev/kvm 2>/dev/null || echo "/dev/kvm ABSENT"
	@echo "== Tools =="; for t in virsh docker ansible make python3 VBoxManage; do printf "%-10s " "$$t"; command -v $$t || echo "missing"; done
