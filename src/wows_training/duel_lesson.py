"""A repeatable hands-on exercise, run by the same rules as a solo conquest battle."""
from uuid import uuid4

from .duel_engine import DuelGame
from .duel_match import DEFAULT_MATCH


FIRING_POINT = 'B'
STEPS = ('command', 'deploy', 'firepower', 'health', 'belt', 'end', 'reserve', 'sortie', 'approach',
         'radar', 'contacts', 'shoot', 'set_trap', 'hold', 'react', 'scout', 'dispatch', 'sail',
         'map_control', 'maneuver', 'torpedo', 'reload', 'return', 'homebound', 'harbor_ready', 'battle', 'complete')
READINGS = {'command', 'firepower', 'health', 'belt', 'reserve', 'contacts', 'map_control', 'reload', 'harbor_ready'}


class GuidedExercise:
    def __init__(self):
        self.id = uuid4().hex
        self.game = DuelGame(seed=37, first=0, battle_mode='conquest', sector_battle=True, config=DEFAULT_MATCH,
                             achievements=((), ()))
        self._step = 'command'
        self.point = None
        self.damage = 0
        self.cruiser, self.scout, self.trap = self._deal(0, ('reef', 'dusk', 'smoke'))
        self.target, = self._deal(1, ('tide',))
        for seat in (0, 1):
            self.game.apply(seat, dict(type='mulligan', cards=[]))

    def _deal(self, seat, keys):
        """Guarantee the exercise's opening cards without adding cards or changing hand size."""
        p = self.game._players[seat]
        cards = [next(c for c in p.hand + p.deck if c.spec.key == key) for key in keys]
        for card in cards:
            if card in p.deck:
                # Keep the normal two starting hulls, including for the opponent.
                hull = card.spec.kind == 'ship'
                other = next(c for c in p.hand if (c.spec.kind == 'ship') == hull and c not in cards)
                a, b = p.hand.index(other), p.deck.index(card)
                p.hand[a], p.deck[b] = card, other
        return cards

    @property
    def step(self):
        return 'complete' if self.game.phase == 'finished' else self._step

    @property
    def can_bot_act(self):
        return self.step == 'battle' and self.game.actor == 1

    def play_bot_turn(self):
        """Play one real opponent action so the panel can show it and wait for reactions."""
        if not self.can_bot_act:
            raise ValueError('当前没有陪练行动')
        self.game.apply(1, self.game.bot_action('cadet'))

    def _matches(self, action):
        kind, uid = action.get('type'), action.get('card')
        if self.step in ('deploy', 'scout'):
            ship = self.cruiser if self.step == 'deploy' else self.scout
            return kind == 'play' and uid == ship.uid
        if self.step == 'radar':
            return kind == 'ability' and uid == self.cruiser.uid and action.get('ability') == 'radar'
        if self.step == 'sortie':
            return kind == 'end' and action.get('contest') == self.cruiser.uid and action.get('point') == FIRING_POINT
        if self.step == 'shoot':
            return kind == 'attack' and uid == self.cruiser.uid and action.get('target') == self.target.uid
        if self.step == 'dispatch':
            return (kind == 'end' and action.get('contest') == self.scout.uid
                    and action.get('point') in self.game.conquest.sites and action['point'] != FIRING_POINT)
        if self.step == 'return':
            return kind == 'end' and action.get('contest') == self.scout.uid and action.get('point') == 'home'
        if self.step == 'maneuver':
            return kind == 'reposition' and uid == self.scout.uid
        if self.step == 'torpedo':
            return kind == 'ability' and uid == self.scout.uid and action.get('ability') == 'torpedo'
        if self.step == 'set_trap':
            return kind == 'set' and uid == self.trap.uid
        if self.step == 'react':
            return kind in ('react', 'pass')
        if self.step == 'battle':
            return True
        return self.step in ('end', 'approach', 'sail', 'hold', 'homebound') and action == {'type':'end'}

    def view(self):
        view = self.game.view(0)
        if self.step != 'battle':
            view['legal'] = [a for a in view['legal'] if self._matches(a)]
            view['command_shortfalls'] = {}
        view['lesson'] = dict(id=self.id, step=self.step, number=STEPS.index(self.step)+1, total=len(STEPS),
                              cruiser=self.cruiser.uid, scout=self.scout.uid, trap=self.trap.uid,
                              damage=self.damage, point=self.point, firing_point=FIRING_POINT, reading=self.step in READINGS)
        if any(c.get('uid') == self.target.uid for c in view['players'][1]['board']):
            view['lesson']['target'] = self.target.uid
        return view

    def read(self, step):
        if step != self.step or step not in READINGS:
            raise ValueError('请按当前教学步骤操作')
        if step == 'reserve':
            self.game.apply(1, dict(type='play', card=self.target.uid))
            self.game.apply(1, dict(type='end', contest=self.target.uid, point=FIRING_POINT))
        self._step = STEPS[STEPS.index(step)+1]

    def apply(self, action):
        step = self.step
        if not isinstance(action, dict) or not self._matches(action):
            raise ValueError('请先完成教学条中高亮的操作')
        before = self.target.hp
        self.game.apply(0, action)
        if self.game.phase == 'finished' or step == 'battle':
            return
        chart = self.game.conquest
        if step in ('sortie', 'approach'):
            enemy_route = chart.passages[1][self.target.uid]
            if enemy_route.arrived and not self.target.equipment.smoke_cover:
                self.game.apply(1, dict(type='ability', card=self.target.uid, ability='smoke', target=self.target.uid))
            self.game.apply(1, dict(type='end'))
            self._step = 'radar' if chart.passages[0][self.cruiser.uid].arrived and self.target.equipment.smoke_cover else 'approach'
        elif step in ('dispatch', 'sail'):
            if step == 'dispatch':
                self.point = action['point']
            self.game.apply(1, dict(type='end'))
            site = self.game.conquest.sites[self.point]
            self._step = 'map_control' if site['owner'] == 0 and chart.passages[0][self.scout.uid].arrived else 'sail'
        elif step in ('return', 'homebound'):
            self.game.apply(1, dict(type='end'))
            self._step = 'homebound' if self.scout.uid in chart.passages[0] else 'harbor_ready'
        else:
            if step == 'shoot':
                self.damage = before-self.target.hp
            elif step == 'hold':
                # Both ships are now on the same front. Leave the fixed smoke if it blocks optical contact.
                def response_shot():
                    return next((a for a in self.game.legal_actions(1) if a['type']=='attack' and
                                a['card']==self.target.uid and a['target']==self.cruiser.uid), None)
                shot=response_shot()
                if shot is None:
                    # Leave the destroyer's fixed smoke patch to acquire the cruiser visually.
                    move=next(a for a in self.game.legal_actions(1) if a['type']=='reposition' and
                              a['card']==self.target.uid and a['lane']==1)
                    self.game.apply(1,move)
                    shot=response_shot()
                self.game.apply(1, shot)
            elif step == 'react':
                self.game.apply(1, dict(type='end'))
            self._step = STEPS[STEPS.index(step)+1]
