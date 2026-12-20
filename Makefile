PYTHON ?= /usr/bin/python3
CONFIG_HOME := $(if $(XDG_CONFIG_HOME),$(XDG_CONFIG_HOME),$(HOME)/.config)
APP := $(HOME)/.local/lib/termberth
.PHONY: test install install-cli

test:
	$(PYTHON) -m unittest discover -s tests -v

install-cli:
	install -d "$(APP)/termberth" "$(HOME)/.local/bin"
	install -d "$(APP)/termberth/desktops" "$(APP)/termberth/terminals"
	install -m 644 LICENSE "$(APP)/LICENSE"
	install -m 644 termberth/*.py termberth/*.toml "$(APP)/termberth/"
	install -m 644 termberth/desktops/*.py termberth/desktops/*.js "$(APP)/termberth/desktops/"
	install -m 644 termberth/terminals/*.py "$(APP)/termberth/terminals/"
	install -m 755 packaging/termberth "$(HOME)/.local/bin/termberth"

install: install-cli
	$(PYTHON) -c 'import dbus, gi'
	install -d "$(CONFIG_HOME)/systemd/user"
	install -m 644 packaging/termberth.service "$(CONFIG_HOME)/systemd/user/termberth.service"
	$(PYTHON) -m termberth init
	@echo "Run termberth setup, or register this line in kitty.conf manually"
	@echo "watcher $(APP)/termberth/terminals/kitty_watcher.py"
