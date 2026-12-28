SLUG := bathroom-comfort-zone
PROJECT_ROOT := $(shell cd ../../.. && pwd)

.PHONY: screenshots

# Renders scenario.json (see `make use-case-data`): overview.png, rooms.png and
# one schedule-<zone>.png per zone, in screenshots/light/ and screenshots/dark/.
screenshots:
	docker run --rm --ipc=host \
		-v "$(PROJECT_ROOT):/app" \
		-e PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
		-e OUTPUT_DIR=/app/docs/use-cases/$(SLUG)/screenshots \
		-e HARNESS_PATH="/docs/use-cases/_harness.html?scenario=/docs/use-cases/$(SLUG)/scenario.json" \
		-e SCENARIO_JSON=/app/docs/use-cases/$(SLUG)/scenario.json \
		mcr.microsoft.com/playwright:v1.49.0-noble \
		bash -c "cd /app/docs && npm install --no-audit --no-fund 2>/dev/null \
		  && node screenshot.js && THEME=dark node screenshot.js"
