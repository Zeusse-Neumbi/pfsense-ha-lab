.PHONY: help check check-i18n check-xml experiments inventory

help: ## Show available targets (offline only in scaffold phase)
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

check: check-i18n check-xml ## Run all offline repository checks (no downloads)
	@echo "check: OK"

check-i18n: ## Verify every EN document has its FR twin and vice versa
	python3 tools/check_i18n.py

check-xml: ## Parse KVM domain XML templates for well-formedness
	python3 tools/check_repo.py

experiments: ## List experiment protocols E01-E08
	@ls -d experiments/E0* | sort

inventory: ## Print read-only host facts (no installs, no downloads)
	@echo "== CPU / RAM =="; nproc; free -h
	@echo "== Disk =="; df -h .
	@echo "== KVM =="; ls -l /dev/kvm 2>/dev/null || echo "/dev/kvm ABSENT"
	@echo "== Tools =="; for t in virsh docker ansible make python3 VBoxManage; do printf "%-10s " "$$t"; command -v $$t || echo "missing"; done
