PYTHON ?= .venv/Scripts/python.exe
ifeq ($(OS),Windows_NT)
  ifneq (,$(wildcard .venv/Scripts/python.exe))
    PYTHON := .venv/Scripts/python.exe
  else
    PYTHON := python
  endif
else
  ifneq (,$(wildcard .venv/bin/python))
    PYTHON := .venv/bin/python
  else
    PYTHON := python3
  endif
endif

.PHONY: demo test reports print-assets

demo:
	$(PYTHON) -m app.demo

test:
	TWILIO_ENABLED=false MSG91_ENABLED=false $(PYTHON) -m pytest -v

reports:
	$(PYTHON) -m ml.generate_reports

print-assets:
	$(PYTHON) -m scripts.build_print_assets
