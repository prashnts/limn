from plot import live as lv


class Printer:
    def __init__(self, tools):
        self.tools = tools

    def query(self, *objs):
        return {'limn': {'tools': self.tools}}


class NoQuery:
    def query(self, *objs):
        raise RuntimeError('the sim')


def knife(p):
    live = lv.Live.__new__(lv.Live)
    live.p = p
    return live


def test_knife_offset_from_its_tag():
    # the tag holds the opposite of where the tip lands (_APPLY_OFFSETS' way)
    live = knife(Printer({'44': {'dx': -1.25, 'dy': -0.97}}))
    assert live.knife_dxy({'holder': 44, 'dxy': (0.0, 0.0)}) == (1.25, 0.97)


def test_tools_toml_wins_and_no_tag_is_zero():
    live = knife(Printer({'44': {'dx': -1.25, 'dy': -0.97}}))
    assert live.knife_dxy({'holder': 44, 'dxy': (0.3, -0.2)}) == (0.3, -0.2)
    assert knife(Printer({})).knife_dxy({'holder': 44}) == (0.0, 0.0)
    assert knife(NoQuery()).knife_dxy({'holder': 44, 'dxy': None}) == (0.0, 0.0)
