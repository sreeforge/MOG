PYTHON ?= python3
.PHONY: check bundle verify

check:
	$(PYTHON) -B -S -m unittest discover -s tests -v

bundle: check
	@test -n "$(BASE)" && test -n "$(PIN)" && test -n "$(DEST)"
	$(PYTHON) -B -S -m capacity.delivery build "$(BASE)" "$(PIN)" "$(DEST)"

verify:
	@test -n "$(BASE)" && test -n "$(PIN)" && test -n "$(DEST)"
	$(PYTHON) -B -S -m capacity.delivery verify "$(BASE)" "$(PIN)" "$(DEST)"
