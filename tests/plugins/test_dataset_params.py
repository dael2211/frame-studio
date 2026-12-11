import pytest
import yaml

from frame_studio.plugins.stage_repo.dataset import DatasetError, _insert_params

ENTRY = {
    "dir": "datasets/x/v1",
    "extract": {"method": "manual", "frames": [{"session": "s1", "file_index": 0, "frame_index": 3}]},
}


def test_insert_keeps_the_comments_and_the_other_keys():
    text = (
        "# head\ncampaigns: [a]\n\n# datasets\ndatasets:\n  old-v1:\n    dir: d\n"
        "\n# Labelled datasets\nlabelled:\n  l: {labels: x}\n"
    )
    out = _insert_params(text, "x-v1", ENTRY)
    data = yaml.safe_load(out)
    assert data["datasets"] == {"old-v1": {"dir": "d"}, "x-v1": ENTRY}
    assert data["labelled"] == {"l": {"labels": "x"}} and data["campaigns"] == ["a"]
    assert "# Labelled datasets" in out and out.index("x-v1") < out.index("# Labelled datasets")


def test_insert_into_an_empty_mapping_of_the_template():
    text = "campaigns: []\n\ndatasets: {}\n#  deck-seg-v1:\n#    dir: datasets/deck-seg/v1\n"
    data = yaml.safe_load(_insert_params(text, "x-v1", ENTRY))
    assert data["datasets"] == {"x-v1": ENTRY}


def test_insert_without_a_datasets_key_is_refused():
    with pytest.raises(DatasetError):
        _insert_params("campaigns: []\n", "x-v1", ENTRY)
