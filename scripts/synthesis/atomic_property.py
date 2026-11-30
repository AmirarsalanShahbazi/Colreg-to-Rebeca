"""A shared atom table for canonical Rebeca Property rendering."""
from decimal import Decimal
import re


class AtomicPredicates:
    def __init__(self):
        self.by_expression = {}
        self.definitions = {}

    def name(self, actor, field, operator, literal):
        expr = f'{actor}.{field} {operator} {literal}'
        key = (actor, field, operator, literal if literal in {'true', 'false'} else Decimal(literal))
        if key in self.by_expression:
            return self.by_expression[key]
        base = f'ap_{actor}_{field}'
        name = base
        if name in self.definitions:
            op = {'>=': 'ge', '>': 'gt', '<=': 'le', '<': 'lt', '==': 'eq', '!=': 'ne'}[operator]
            value = literal.replace('-', 'neg_').replace('.', '_')
            disambiguated = f'{base}_{op}_{re.sub(r"[^A-Za-z0-9_]", "_", value)}'
            name = disambiguated
            sequence = 2
            while name in self.definitions:
                name = f'{disambiguated}_{sequence}'
                sequence += 1
        self.by_expression[key] = name
        self.definitions[name] = expr
        return name

    def render(self):
        return ('  define {\n'
                + ''.join(f'    {name} = ({expr});\n' for name, expr in self.definitions.items())
                + '  }\n')
