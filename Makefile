-include Makefile.local
HA_USER ?= root
HA_HOST ?= homeassistant.local
HA_COMPONENT_DIR = /config/custom_components/climate_manager
SRC_DIR = custom_components/climate_manager
VERSION := $(shell python3 -c "import json; print(json.load(open('$(SRC_DIR)/manifest.json'))['version'])")

.PHONY: build deploy test lint logs screenshots use-case-data use-case-screenshots release diagrams

build:
	cd frontend && npm install --no-audit --no-fund && npm run build

deploy: build
	ssh $(HA_USER)@$(HA_HOST) "mkdir -p $(HA_COMPONENT_DIR)"
	tar -C $(SRC_DIR) \
		--exclude='__pycache__' \
		--exclude='*.pyc' --exclude='*.pyo' \
		-czf - . | ssh $(HA_USER)@$(HA_HOST) "tar -C $(HA_COMPONENT_DIR) -xzf -"
	ssh $(HA_USER)@$(HA_HOST) "ha core restart"

release: build
	@mkdir -p dist
	@rm -f dist/climate_manager.zip
	cd custom_components/climate_manager && zip -r ../../dist/climate_manager.zip . \
		-x "./__pycache__/*" \
		-x "*/__pycache__/*" \
		-x "*.pyc" -x "*.pyo" -x "*.map" -x ".gitignore" -x "*/.gitignore"
	@echo "Release archive: dist/climate_manager.zip (v$(VERSION))"

test:
	pixi run test -v

lint:
	pixi run lint

logs:
	ssh $(HA_USER)@$(HA_HOST) "ha core logs -f"

screenshots: build
	@mkdir -p docs/screenshots
	docker run --rm --ipc=host \
		-v "$$(pwd):/app" \
		-e PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
		mcr.microsoft.com/playwright:v1.49.0-noble \
		bash -c "cd /app/docs && npm install --no-audit --no-fund 2>/dev/null \
		  && node screenshot.js && THEME=dark node screenshot.js"
	$(MAKE) use-case-screenshots

diagrams:
	@for theme in light dark; do \
		docker run --rm -v "$$(pwd)/docs:/data" \
			ghcr.io/likec4/likec4:1.62.0 export png --flat -f context -f "co*" \
			--theme $$theme -o /data/diagrams/$$theme /data/likec4 \
			|| exit 1; \
	done

use-case-data:
	pixi run use-case-data

use-case-screenshots: use-case-data
	@for dir in docs/use-cases/*/; do \
		if [ -f "$$dir/Makefile" ]; then \
			echo "--- $$dir ---"; \
			$(MAKE) -C "$$dir" screenshots; \
		fi \
	done
