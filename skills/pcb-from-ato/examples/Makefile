# auto-pcb: .ato -> kicad_pcb -> freerouting -> gerber
#
#   make build    ato build (type check, part pick, ERC) -> board/layouts/default/default.kicad_pcb
#   make place    put the footprints where board/placement.txt says
#   make pre      antenna keep-out, before routing
#   make unroute  rip up unlocked routing before re-routing
#   make dsn      export Specctra DSN from the layout
#   make route    Freerouting, headless -> .ses
#   make ses      read the session file back into the layout
#   make post     ring electrode copper, mask openings, ground pour
#   make labels   move reference labels off other parts, 1.0mm (JLCPCB minimum)
#   make drc      DRC (fails on violations)
#   make docs     docs/netlist.md and docs/schematic.svg (atopile emits no schematic)
#   make gerber   gerbers + Excellon drill into out/gerber
#   make jlcpcb   gerber zip + BOM + placement file for a JLCPCB PCBA order
#                 (not part of `all`: rerun it after any part change, or the BOM goes stale)
#   make all      the whole chain, build included
#   make all-plane  same, but the ground pour is poured before routing
#   make fresh    throw the layout away and rebuild it (needed when parts change)
#
# `make build` needs `ato auth login` once: atopile 0.15.8 refuses to pick parts signed out.

ATO        ?= $(HOME)/.local/bin/ato
KICAD_APP  ?= /Applications/KiCad/KiCad.app
KICAD_CLI  ?= $(KICAD_APP)/Contents/MacOS/kicad-cli
KICAD_PY   := $(shell ./scripts/kicad_python.sh)
BUILD      ?= default

PCB  := board/layouts/$(BUILD)/$(BUILD).kicad_pcb
BOM  := board/build/builds/$(BUILD)/$(BUILD).bom.csv
OUT  := out
DSN  := $(OUT)/$(BUILD).dsn
SES  := $(OUT)/$(BUILD).ses
PASSES ?= 20

PLACEMENT := board/placement_$(BUILD).txt

.PHONY: all build place pre post labels unroute dsn route ses drc gerber jlcpcb netlist schematic docs fresh clean
all: build place pre unroute dsn route ses post labels drc gerber

# for boards where the ground pour has to exist before routing, so the router
# sees a plane instead of having to stitch every ground pad. Each stage runs in
# its own make so the pour is both exported and refilled afterwards.
all-plane:
	$(MAKE) build place pre post
	$(MAKE) unroute dsn route ses
	$(MAKE) post labels drc gerber

# pcbnew 10 writes forms atopile's board parser rejects, so clean the layout
# before handing it back to `ato build`.
build:
	if [ -f $(PCB) ]; then python3 scripts/sanitize_pcb.py $(PCB); fi
	cd board && $(ATO) build --build $(BUILD)
	python3 scripts/prune_fp_lib_table.py board/layouts/$(BUILD)/fp-lib-table

# atopile keeps nets out of footprints it swaps in place, so start the layout
# over whenever the part selection changes.
fresh:
	mkdir -p $(OUT)
	if [ -f $(PCB) ]; then mv $(PCB) $(OUT)/$(BUILD)-previous.kicad_pcb; fi
	$(MAKE) build place pre

place:
	$(KICAD_PY) scripts/place.py $(PCB) $(PLACEMENT)

pre:
	$(KICAD_PY) scripts/finish_board.py $(PCB) pre

post:
	$(KICAD_PY) scripts/finish_board.py $(PCB) post

$(OUT):
	mkdir -p $(OUT)

unroute:
	$(KICAD_PY) scripts/unroute.py $(PCB)

dsn: | $(OUT)
	$(KICAD_PY) scripts/export_dsn.py $(PCB) $(DSN)

route: | $(OUT)
	./scripts/route.sh $(DSN) $(SES) $(PASSES)

ses:
	$(KICAD_PY) scripts/import_ses.py $(PCB) $(SES)

# silkscreen and Fab only; routing and pours are left alone
labels:
	$(KICAD_PY) scripts/place_labels.py $(PCB)

drc: | $(OUT)
	$(KICAD_CLI) pcb drc --severity-error --exit-code-violations \
		--format json -o $(OUT)/$(BUILD)-drc.json $(PCB)

DOCS := docs

docs: netlist schematic

$(DOCS):
	mkdir -p $(DOCS)

netlist: | $(DOCS)
	$(KICAD_PY) scripts/netlist_diagram.py $(PCB) $(DOCS)/netlist.md $(BOM)

# the drawing is hand-laid-out but refuses to render if it stops matching the netlist
schematic: netlist
	python3 scripts/draw_schematic.py $(DOCS)/netlist.md $(DOCS)/schematic.svg

# only the layers a fab uses: Fab, Courtyard and User layers in an order zip
# can be mistaken for the board outline.
GERBER_LAYERS := F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts

gerber: | $(OUT)
	rm -rf $(OUT)/gerber $(OUT)/$(BUILD)-gerber.zip
	mkdir -p $(OUT)/gerber
	$(KICAD_CLI) pcb export gerbers --no-protel-ext --layers $(GERBER_LAYERS) \
		-o $(OUT)/gerber/ $(PCB)
	$(KICAD_CLI) pcb export drill --format excellon --excellon-separate-th -o $(OUT)/gerber/ $(PCB)
	cd $(OUT)/gerber && zip -q -r ../$(BUILD)-gerber.zip . && echo "packaged $(OUT)/$(BUILD)-gerber.zip"

# what the PCBA order form asks for. See docs/jlcpcb.md before uploading.
# parts left out of assembly and soldered by hand, by atopile instance name
# (designators change on every rebuild). Through-hole connectors cost an
# extended-part fee plus a hand-soldering fee each.
HAND_SOLDER ?=

jlcpcb: gerber
	mkdir -p $(OUT)/jlcpcb
	cp $(OUT)/$(BUILD)-gerber.zip $(OUT)/jlcpcb/gerber.zip
	$(KICAD_CLI) pcb export pos --format csv --units mm --side both \
		-o $(OUT)/$(BUILD).pos.csv $(PCB)
	python3 scripts/jlcpcb_files.py $(OUT)/$(BUILD).pos.csv $(BOM) $(OUT)/jlcpcb \
		$(if $(HAND_SOLDER),$(PCB) $(HAND_SOLDER))

clean:
	rm -rf $(OUT)
