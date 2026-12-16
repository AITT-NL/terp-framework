"""The access guide's choices must compose the row and tenant boundaries it promises."""

import re

from terp.cli import guide, main, new_module
from terp.cli.profiles import get_profile


def test_the_guide_matrix_preserves_both_access_choices():
    text = guide("access")
    matrix = re.search(
        r"row access +tenant scope: tenant +tenant scope: application\n(.*?)\n\n",
        text,
        re.DOTALL,
    )
    assert matrix is not None, "the guide must map both choices to a profile"
    rows = [line.split() for line in matrix[1].splitlines()]
    assert {row[0] for row in rows} == {"owner", "owner-writes", "shared"}
    assert len(rows) == 3
    for row, tenant_profile, application_profile in rows:
        for scoped, name in ((True, tenant_profile), (False, application_profile)):
            profile = get_profile(name)
            assert profile.row_access == row.replace("-", "_")
            assert ("TenantScopedMixin" in profile.model_mixins) == scoped
            assert (profile.service_base == "TenantScopedService") == scoped
            assert ("OwnedMixin" in profile.model_mixins) == (row != "shared")


def test_the_printed_tenant_owner_writes_command_generates_that_profile(tmp_path):
    command = re.search(r"^ +terp new module bookings (.+)$", guide("access"), re.MULTILINE)
    assert command is not None
    actual, expected = tmp_path / "command", tmp_path / "profile"
    main(["new", "module", "bookings", *command[1].split(), "--root", str(actual)])
    paths = new_module("bookings", root=expected, profile="tenant-owner-writes")
    for path in paths:
        assert (actual / path.relative_to(expected)).read_bytes() == path.read_bytes()
