# Googol on Docker. Usage: make <target>   (DOCKER_COMPOSE="podman compose" picks another engine)
#   config  generates googol.properties from the backend's googol.properties.example, with the Docker service names
#   build   builds the image          up      starts everything in the background
#   down    stops it (data is kept)   clean   stops it and deletes the volumes (data and logs)
#   logs    follows the logs          ps      lists the containers
#   client  opens the text menu       compose prints the final compose file
DOCKER_COMPOSE ?= docker compose
BACKEND := ../../app/services/backend
GATEWAYS := gateway:9090
BARRELS := barrel1:9101,barrel2:9102

.PHONY: config build up down clean logs ps client compose

# Only GATEWAYS and BARRELS differ from the backend file; always regenerated so the two never drift apart.
config:
	sed -e 's|^GATEWAYS=.*|GATEWAYS=$(GATEWAYS)|' -e 's|^BARRELS=.*|BARRELS=$(BARRELS)|' $(BACKEND)/resources/googol.properties.example > googol.properties

build: config
	$(DOCKER_COMPOSE) build

up: config
	$(DOCKER_COMPOSE) up -d --build

down:
	$(DOCKER_COMPOSE) --profile client down

clean:
	$(DOCKER_COMPOSE) --profile client down --volumes

logs:
	$(DOCKER_COMPOSE) logs -f

ps:
	$(DOCKER_COMPOSE) ps

client: config
	$(DOCKER_COMPOSE) run --rm client

compose: config
	$(DOCKER_COMPOSE) config
