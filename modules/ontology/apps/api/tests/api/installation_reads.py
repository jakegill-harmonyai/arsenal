"""Exercise the legacy installation-wide read endpoints using the same query assertions."""

from industrialize.ontology.sdk import Ontology


class InstallationReads(Ontology):
    def __init__(self, client):
        self._connect("http://testserver", client, 30)
