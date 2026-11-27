"""Validate imported data and delegate all database access to ElDBScheme."""
from dataclasses import dataclass
from ElData.ElDBDataProj import groupedComponents, takePreviousComponent
import json

from ElData.ElDBScheme import COMPONENT_FIELDS, DBError, DBScheme
from ElPartsPluginApi.importers import PluginError
from .protocol import json_text, project_from_dict, project_to_dict


@dataclass(frozen=True)
class ImportChanges:
    """Describe grouped component differences for the import preview.

    @attr added [tuple[str]] References of newly introduced groups.
    @attr changed [tuple[str]] References of groups with modified requirements.
    @attr removed [tuple[str]] References of groups no longer present in the import.
    @attr unchanged [tuple[str]] References of unchanged groups.
    """
    added: tuple
    changed: tuple
    removed: tuple
    unchanged: tuple


def component_row(component):
    """Convert an external component to an intermediate import row before BOM grouping.

    @param component [ImportedComponent] Validated individual source position.
    @return [dict] Portable field values; in_bom is consumed before persistence.
    """
    return dict(external_id=component.external_id, reference=component.reference,
                kind=component.kind, value_raw=component.value_raw,
                nominal_value=component.nominal.value if component.nominal else None,
                nominal_unit=component.nominal.unit if component.nominal else None,
                model=component.model, symbol_id=component.symbol_id, footprint=component.footprint,
                description=component.description, in_bom=int(component.in_bom),
                on_board=int(component.on_board), dnp=int(component.dnp),
                properties_json=json_text(component.properties))


class ProjectRepository:
    """Coordinate imported project data and deltas; holds a DBScheme, not SQL queries."""

    def __init__(self, conn):
        """Use a DBScheme (application) or borrowed sqlite3.Connection (compatibility/tests)."""
        self.scheme = DBScheme.using(conn)

    def _rows(self, project_id):
        """Get component dictionaries for an int project ID or an empty map for None."""
        return self.scheme.loadProjectComponents(project_id)

    def changes(self, project, project_id=None):
        """Compare incoming groups while preserving the existing local-state boundaries.

        @param project [ImportedProject] Validated importer result.
        @param project_id [int, None] Existing project; None previews a new project.
        @return [ImportChanges] Added, changed, removed and unchanged group references.
        """
        project_to_dict(project)
        previous = self._rows(project_id)
        added, changed, unchanged = [], [], []
        rows = groupedComponents([component_row(component) for component in project.components],
                                 previous=previous, matches=self.matches(project_id) if project_id is not None else {})
        for row in rows:
            old = takePreviousComponent(previous, row)
            if old is None:
                added.append(row['reference'])
            elif (any(row[key] != old[key] for key in COMPONENT_FIELDS if key != 'properties_json')
                  or json.loads(row['properties_json']) != json.loads(old['properties_json'])):
                changed.append(row['reference'])
            else:
                unchanged.append(row['reference'])
        return ImportChanges(tuple(added), tuple(changed),
                             tuple(row['reference'] for row in previous.values()), tuple(unchanged))

    def save(self, project, plugin_id, source_uri, project_id=None):
        """Validate ImportedProject, delegate atomic save and return its int database ID.

        @param project [ImportedProject] Full source result, before database grouping.
        @param plugin_id [str] Importer identity; source_uri [str] Source passed to it.
        @param project_id [int, None] Existing project, or None for a new card.
        @return [int] Saved project identity after the atomic import and demand reconciliation.
        """
        project = project_from_dict(project_to_dict(project))
        rows = [component_row(component) for component in project.components]
        metadata = dict(name=project.name, descr=project.description, external_id=project.external_id,
                        properties_json=json_text(project.properties))
        try:
            return self.scheme.saveImportedProject(metadata, rows, plugin_id, source_uri, project_id)
        except DBError as exc:
            raise PluginError(str(exc)) from exc

    def delete(self, project_id):
        """Delegate deletion of an int project ID; stock cards are retained."""
        try:
            self.scheme.deleteImportedProject(project_id)
        except DBError as exc:
            raise PluginError(str(exc)) from exc

    def components(self, project_id):
        """Return component dictionaries for an int project ID."""
        return list(self._rows(project_id).values())

    def matches(self, project_id):
        """Return confirmed matches keyed by component ID for an int project ID."""
        return self.scheme.loadProjectMatches(project_id)

    def set_match(self, component_id, part_id=None):
        """Confirm int component/stock IDs; part_id=None removes the selected match."""
        try:
            self.scheme.setProjectMatch(component_id, part_id)
        except DBError as exc:
            raise PluginError(str(exc)) from exc
