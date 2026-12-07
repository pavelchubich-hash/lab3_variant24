"""XML serialization and parsing helpers for HTTP API."""

import xml.etree.ElementTree as element_tree

STATUS_OK = "ok"
EMPTY_LENGTH = 0
IDX_ZERO = 0
IDX_ONE = 1
IDX_TWO = 2
IDX_THREE = 3
IDX_FOUR = 4
IDX_FIVE = 5
IDX_SIX = 6


def create_element_with_text(
    tag: str, text_val: str
) -> element_tree.Element:
    """Create an XML element with inner text."""
    elem = element_tree.Element(tag)
    elem.text = str(text_val)
    return elem


def serialize_id_response(identifier: int) -> str:
    """Serialize single identifier response to XML string."""
    root = element_tree.Element("response", {"status": STATUS_OK})
    root.append(create_element_with_text("identifier", str(identifier)))
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def serialize_status_response(success: bool) -> str:
    """Serialize boolean operation status to XML string."""
    root = element_tree.Element("response", {"status": STATUS_OK})
    val = "true" if success else "false"
    root.append(create_element_with_text("success", val))
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def serialize_error(code: int, message: str) -> str:
    """Serialize error status and message to XML string."""
    root = element_tree.Element("error")
    root.append(create_element_with_text("code", str(code)))
    root.append(create_element_with_text("message", message))
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def _append_person_node(
    parent: element_tree.Element, item: tuple
) -> None:
    """Append person entity sub elements to parent XML node."""
    node = element_tree.SubElement(parent, "person")
    node.append(create_element_with_text("identifier", str(item[IDX_ZERO])))
    node.append(create_element_with_text("created", str(item[IDX_ONE])))
    node.append(create_element_with_text("ip", item[IDX_TWO]))
    node.append(create_element_with_text("platform", item[IDX_THREE]))
    node.append(create_element_with_text("user_agent", item[IDX_FOUR]))


def serialize_persons(persons: list) -> str:
    """Serialize list of persons to XML string."""
    root = element_tree.Element("persons")
    for item in persons:
        _append_person_node(root, item)
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def _append_command_node(
    parent: element_tree.Element, item: tuple
) -> None:
    """Append command entity sub elements to parent XML node."""
    node = element_tree.SubElement(parent, "command")
    node.append(create_element_with_text("identifier", str(item[IDX_ZERO])))
    node.append(create_element_with_text("created", str(item[IDX_ONE])))
    node.append(create_element_with_text("data", item[IDX_TWO]))
    node.append(create_element_with_text("person", str(item[IDX_THREE])))
    node.append(create_element_with_text("tags", item[IDX_FOUR]))
    node.append(create_element_with_text("status", item[IDX_FIVE]))
    node.append(create_element_with_text("triggered", str(item[IDX_SIX])))


def serialize_commands(commands: list) -> str:
    """Serialize list of commands to XML string."""
    root = element_tree.Element("commands")
    for item in commands:
        _append_command_node(root, item)
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def _append_result_node(
    parent: element_tree.Element, item: tuple
) -> None:
    """Append result entity sub elements to parent XML node."""
    node = element_tree.SubElement(parent, "result")
    node.append(create_element_with_text("identifier", str(item[IDX_ZERO])))
    node.append(create_element_with_text("created", str(item[IDX_ONE])))
    node.append(create_element_with_text("result", item[IDX_TWO]))
    node.append(create_element_with_text("status", item[IDX_THREE]))
    node.append(create_element_with_text("exception", item[IDX_FOUR]))
    node.append(create_element_with_text("command", str(item[IDX_FIVE])))


def serialize_results(results: list) -> str:
    """Serialize list of results to XML string."""
    root = element_tree.Element("results")
    for item in results:
        _append_result_node(root, item)
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def serialize_report(items: list) -> str:
    """Serialize report rows of tags and result to XML string."""
    root = element_tree.Element("report")
    for item in items:
        node = element_tree.SubElement(root, "item")
        node.append(create_element_with_text("tags", str(item[IDX_ZERO])))
        node.append(create_element_with_text("result", str(item[IDX_ONE])))
    return element_tree.tostring(root, encoding="utf-8").decode("utf-8")


def parse_xml_to_dict(xml_text: str) -> dict:
    """Parse XML string into flat dictionary structure."""
    if len(xml_text.strip()) == EMPTY_LENGTH:
        return {}
    root = element_tree.fromstring(xml_text)
    data = {}
    for child in root:
        data[child.tag] = child.text if child.text is not None else ""
    return data


def parse_xml_items(xml_text: str, item_tag: str) -> list:
    """Parse list of entity items from XML text."""
    if len(xml_text.strip()) == EMPTY_LENGTH:
        return []
    root = element_tree.fromstring(xml_text)
    items = []
    for elem in root.findall(item_tag):
        row = {}
        for child in elem:
            row[child.tag] = child.text if child.text is not None else ""
        items.append(row)
    return items
