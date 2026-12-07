# The model card (params.toml) in SI units, with a way to change any number for a case or a sweep:
#   p = load(); q = p.but(cam__overlap_flat_mm=0.3, tool__mass_g=48)
import tomllib
from copy import deepcopy
from pathlib import Path

CARD = Path(__file__).with_name('params.toml')

# suffix -> factor to SI
UNITS = {'_mm': 1e-3, '_g': 1e-3, '_N': 1.0, '_s': 1.0, '_deg': 1.0, '_N_per_mm': 1e3, '_Nmm': 1e-3,
         '_Nmm_per_deg': 1e-3, '_mm_per_unit': 1e-3, '_units_s': 1.0}


class Params:
    '''Sections of the card as attributes; each value as written in the card (cards.cam.overlap_flat_mm) and
    in SI through si('cam', 'overlap_flat_mm').'''

    def __init__(self, card):
        self.card = card

    def __getattr__(self, section):
        try:
            return _Section(self.card[section])
        except KeyError:
            raise AttributeError(section) from None

    def si(self, section, name):
        value = self.card[section][name]
        for suffix in sorted(UNITS, key=len, reverse=True):
            if name.endswith(suffix):
                return value * UNITS[suffix]
        return value

    def but(self, **changes):
        '''A copy with some numbers changed: section__name=value.'''
        card = deepcopy(self.card)
        for key, value in changes.items():
            section, name = key.split('__', 1)
            if name not in card[section]:
                raise KeyError(f'{section}.{name} is not on the card')
            card[section][name] = value
        return Params(card)

    def sources(self):
        return {s: v.get('source', '?') for s, v in self.card.items() if isinstance(v, dict)}


class _Section:
    def __init__(self, values):
        self.__dict__.update(values)


def load(path=CARD):
    return Params(tomllib.loads(path.read_text()))
