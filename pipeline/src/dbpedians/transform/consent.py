"""Prototype source retention policy, invoked only after verified WebID identity.

An affirmative RDF term is a necessary technical condition, not by itself
informed consent. Live publication deliberately does not install this policy
or write raw source artifacts until the owner reviews actual storage scope.
"""
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from .validator import D

CONSENT = D.consentToStoreAndProcess
SOURCE_CONSENT_SHAPE = D.SourceStorageConsentShape


def consent_to_store(entry, graph, person):
    """Require one typed boolean true on the verified source WebID only."""
    if not entry.enabled or not isinstance(person, URIRef):
        return False
    values = set(graph.objects(person, CONSENT))
    if len(values) != 1:
        return False
    value = next(iter(values))
    return (isinstance(value, Literal) and value.datatype == XSD.boolean
            and not value.ill_typed and str(value) in {"true", "1"} and value.value is True)
