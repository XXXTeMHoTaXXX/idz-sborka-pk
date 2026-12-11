"""Обратный вывод. Модели комплектующих и цели здесь не зашиты."""
from pathlib import Path

TRUE = 'ДОКАЗАНО'
FALSE = 'ОПРОВЕРГНУТО'
UNKNOWN = 'НЕДОСТАТОЧНО ДАННЫХ'


def fact(text):
    if '=' not in text:
        raise ValueError('Нужен факт объект=значение: ' + text)
    key, value = text.split('=', 1)
    key, value = key.strip(), value.strip()
    if not key or not value:
        raise ValueError('Пустой объект или значение: ' + text)
    return key, value


def parse_rule(text, number):
    if not text.startswith('ЕСЛИ ') or ' ТО ' not in text:
        raise ValueError('Нужна запись ЕСЛИ ... ТО ...')
    left, right = text[5:].split(' ТО ', 1)
    return {'id': 'R' + str(number).zfill(3),
            'conditions': [fact(x) for x in left.split(' И ')],
            'result': fact(right), 'text': text}


def parse_rules(text):
    rules, seen = [], set()
    for line_number, text in enumerate(text.splitlines(), 1):
        text = text.strip()
        if not text or text.startswith('#'):
            continue
        if text in seen:
            raise ValueError('Повтор правила в строке ' + str(line_number))
        try:
            rules.append(parse_rule(text, len(rules) + 1))
        except ValueError as error:
            raise ValueError('Строка ' + str(line_number) + ': ' + str(error)) from error
        seen.add(text)
    if not rules:
        raise ValueError('База правил пуста')
    return rules


def load_rules(path):
    return parse_rules(Path(path).read_text(encoding='utf-8'))


def load_facts(path):
    facts = {}
    for text in Path(path).read_text(encoding='utf-8').splitlines():
        text = text.strip()
        if not text or text.startswith('#'):
            continue
        key, value = fact(text)
        if key in facts:
            raise ValueError('Факт указан дважды: ' + key)
        facts[key] = value
    return facts


class BackwardEngine:
    """Один объект - один сеанс: факты, ответы, индекс правил и дерево доказательства."""
    def __init__(self, rules, initial, questions=None, ask=None, refresh=None):
        self.initial = initial.copy()
        self.facts = initial.copy()
        self.questions = questions or {}
        self.ask = ask
        self.refresh = refresh
        self.asked = set()
        self.proved = set()
        self.index = {}
        self.derived_keys = {r['result'][0] for r in rules}
        self.calls = 0
        self.used_rules = set()
        for rule in rules:
            self.index.setdefault(rule['result'], []).append(rule)

    def prove(self, goal, active=None):
        # active - текущая цепочка подцелей, а не все ранее посещённые узлы.
        active = set() if active is None else active
        self.calls += 1
        key, value = goal
        node = {'goal': key + '=' + value, 'status': UNKNOWN,
                'reason': '', 'attempts': []}
        if key in self.initial:
            node['status'] = TRUE if self.initial[key] == value else FALSE
            node['reason'] = 'Исходный факт: ' + key + '=' + self.initial[key]
            return node
        if goal in self.proved:
            node.update(status=TRUE, reason='Ранее доказанный факт')
            return node
        if goal in active:
            node['reason'] = 'Цикл: подцель уже находится в текущей цепочке'
            return node
        if len(active) >= 80:
            node['reason'] = 'Достигнут предел глубины 80'
            return node
        candidates = self.index.get(goal, [])
        if not candidates:
            # Спрашиваем только входной объект, а не готовое заключение.
            if key not in self.derived_keys and key in self.questions:
                if key not in self.asked and self.ask is not None:
                    self.asked.add(key)
                    answer = self.ask(key, self.questions[key], node['goal'])
                    if answer is not None:
                        if answer not in self.questions[key]['values']:
                            raise ValueError('Недопустимый ответ для ' + key)
                        self.initial[key] = answer
                        self.facts[key] = answer
                        if self.refresh is not None:
                            measured = self.refresh(self.initial)
                            self.initial.update(measured)
                            self.facts.update(measured)
                if key in self.initial:
                    node['status'] = TRUE if self.initial[key] == value else FALSE
                    node['reason'] = 'Ответ пользователя: ' + key + '=' + self.initial[key]
                    return node
            node['reason'] = 'Нет сведений или правил для этой подцели'
            return node
        has_unknown = False
        for rule in candidates:
            attempt = {'rule': rule['id'], 'text': rule['text'],
                       'status': TRUE, 'children': []}
            for condition in rule['conditions']:
                child = self.prove(condition, active | {goal})
                attempt['children'].append(child)
                if child['status'] == FALSE:
                    attempt['status'] = FALSE
                    break  # Для И достаточно одного ложного условия.
                if child['status'] == UNKNOWN:
                    attempt['status'] = UNKNOWN
                    # Проверяем остальные: явный отказ сильнее неизвестности.
            node['attempts'].append(attempt)
            if attempt['status'] == TRUE:
                if key in self.facts and self.facts[key] != value:
                    raise ValueError('Конфликт выведенных значений для ' + key)
                self.facts[key] = value
                self.proved.add(goal)
                self.used_rules.add(rule['id'])
                node.update(status=TRUE, reason='Доказано правилом ' + rule['id'])
                return node
            if attempt['status'] == UNKNOWN:
                has_unknown = True
        node['status'] = UNKNOWN if has_unknown else FALSE
        node['reason'] = ('Остались неизвестные подцели' if has_unknown
                          else 'Все способы доказательства отвергнуты')
        return node


def explain(node, indent=0):
    lines = ['  ' * indent + node['goal'] + ' -> ' + node['status'],
             '  ' * indent + '  ' + node['reason']]
    for attempt in node['attempts']:
        lines.append('  ' * (indent + 1) + attempt['rule'] + ': ' + attempt['status'])
        for child in attempt['children']:
            lines.extend(explain(child, indent + 2))
    return lines


def compact_explain(node, indent=0):
    """Для экрана: успешная ветвь или причина отказа. Полный перебор сохраняется отдельно."""
    lines = ['  ' * indent + node['goal'] + ' -> ' + node['status']]
    if not node['attempts']:
        return lines + ['  ' * (indent + 1) + node['reason']]
    if node['status'] == TRUE:
        attempts = [a for a in node['attempts'] if a['status'] == TRUE][-1:]
    elif len(node['attempts']) > 1:
        lines.append('  ' * (indent + 1) + node['reason'] + '; вариантов: ' + str(len(node['attempts'])))
        return lines
    else:
        attempts = node['attempts']
    for attempt in attempts:
        lines.append('  ' * (indent + 1) + attempt['rule'])
        for child in attempt['children']:
            if node['status'] == TRUE or child['status'] != TRUE:
                lines.extend(compact_explain(child, indent + 2))
    return lines
