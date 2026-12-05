PYTHON ?= python
TERRAFORM ?= terraform
PROMETHEUS_IMAGE ?= prom/prometheus:v3.0.0
ALERTMANAGER_IMAGE ?= prom/alertmanager:v0.27.0

.PHONY: all validate assets test budgets dashboards synthetic rightsize genai tf-validate promtool amtool verify clean

all: validate rightsize genai

validate: assets test

assets:
	$(PYTHON) scripts/validate_assets.py

test:
	$(PYTHON) -m unittest discover -s tests -v

budgets:
	$(PYTHON) scripts/render_budget_rules.py

dashboards:
	$(PYTHON) dashboards/build.py

synthetic:
	$(PYTHON) scripts/generate_synthetic_usage.py

rightsize:
	$(PYTHON) scripts/rightsize_7d.py \
		--usage data/synthetic/prom_usage_7d.json \
		--requests data/synthetic/workloads_requests.json \
		--prices pricing/price-list.yaml \
		--out reports/rightsize-7d.csv \
		--markdown reports/rightsize-7d.md

genai:
	$(PYTHON) scripts/generate_synthetic_genai_usage.py
	$(PYTHON) scripts/genai_chargeback.py

tf-validate:
	$(TERRAFORM) -chdir=terraform/reconciliation fmt -check -recursive
	$(TERRAFORM) -chdir=terraform/reconciliation init -backend=false -input=false
	$(TERRAFORM) -chdir=terraform/reconciliation validate

# Optional: real PromQL syntax check. Requires Docker.
promtool:
	$(PYTHON) scripts/export_prometheus_rules.py --out-dir .verify-tmp/promtool
	docker run --rm -v "$(CURDIR):/work" -w /work --entrypoint promtool \
		$(PROMETHEUS_IMAGE) check rules \
		.verify-tmp/promtool/opencost-allocation-extension.yaml \
		.verify-tmp/promtool/opencost-idle-extension.yaml \
		.verify-tmp/promtool/opencost-budget-alerts.yaml \
		.verify-tmp/promtool/opencost-genai-chargeback.yaml

# Optional: real Alertmanager config check. Requires Docker.
amtool:
	docker run --rm -v "$(CURDIR):/work" -w /work --entrypoint amtool \
		$(ALERTMANAGER_IMAGE) check-config kubernetes/alertmanager/alertmanager-config.yaml

verify:
	$(PYTHON) scripts/verify.py

clean:
	rm -rf reports/*.md reports/*.csv .verify-tmp
