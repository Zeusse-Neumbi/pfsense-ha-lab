LATEXMK ?= latexmk
XELATEX_FLAGS ?= -xelatex -interaction=nonstopmode -halt-on-error

.PHONY: all en fr clean
all: en fr

en: main.en.pdf
fr: main.fr.pdf

main.%.pdf: main.%.tex figures/*.png
	$(LATEXMK) $(XELATEX_FLAGS) $<

clean:
	$(LATEXMK) -C main.en.tex main.fr.tex
	rm -f *.aux *.fls *.fdb_latexmk *.log *.out *.xdv *.pdf
