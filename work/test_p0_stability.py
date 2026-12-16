"""Offline regression tests for battle roster and settlement state."""
import struct
import unittest
from unittest.mock import patch, Mock
import flash_bot as f

UID = 987654321
A,B,C,D,E,F = range(1600000001,1600000007)


def segment(ct, hp=0, maximum=0, skill=0, **kw):
    return dict(userID=UID, petcatchtime=ct, remainHp=hp, maxHp=maximum,
                skillID=skill, **kw)


class Stability(unittest.TestCase):
    def replay(self, roster, rounds=(), mode=1):
        bot = f.FlashBot(UID, mode)
        bot._policy = False
        bot.pets = [dict(catchTime=x, id=37, skills=[]) for x in range(A,F+1)]
        bot.battle_team = [A,B,C] if mode == 1 else list(range(A,F+1))
        body = struct.pack('>I'+'I'*len(roster), UID,*roster)
        frames = [(2504,body)] + [(2505,bytes([i])) for i,_ in rounds] + [(2506,bytes(40))]
        bot.send = Mock()
        def stream():
            for frame in frames:
                if frame[0] == 2505:
                    bot._last_sent_skill = 123
                yield frame
        bot.read_frames = Mock(side_effect=[(stream(),False)])
        decoded = {bytes([i]): dict(round=i,segments=s) for i,s in rounds}
        with patch.object(f,'_rt'), patch.object(f,'log'), patch.object(f,'_dump_frame'), \
                patch.object(f._SEER_BATTLE,'decode_use_skill_info', side_effect=decoded.__getitem__):
            bot._battle(123,240)
        return bot

    def test_replacement(self):
        self.assertEqual(self.replay([D,E,F]).battle_team,[D,E,F])

    def test_order(self):
        self.assertEqual(self.replay([C,A,B]).battle_team,[C,A,B])

    def test_partial(self):
        self.assertEqual(self.replay([D]).battle_team,[A,B,C])

    def test_six(self):
        self.assertEqual(self.replay([F,E,D,C,B,A],mode=2).battle_team,[F,E,D,C,B,A])

    def test_settlement_fallback(self):
        s=segment(A,50,100,1,changehps=[dict(id=x,hp=100) for x in [D,E,999]])
        self.assertEqual(self.replay([],[(1,[s])]).battle_team,[A,D,E])

    def test_duplicate(self):
        s=segment(A,50,100,1)
        self.assertEqual(self.replay([A,B,C],[(1,[s]),(1,[s])]).stat_rounds,1)

    def test_changed_lead(self):
        s=segment(D,50,100,1,changehps=[dict(id=x,hp=100) for x in [E,F]])
        self.assertEqual(self.replay([],[(1,[s])]).battle_team,[D,E,F])

    def test_unknown_across_switch(self):
        rounds=[(1,[segment(A)]),(2,[segment(B)])]
        self.assertFalse(self.replay([A,B,C],rounds)._anomaly_stop)

    def test_extra_attack(self):
        rounds=[(1,[segment(A),segment(A)]),(2,[segment(A),segment(A,50,100,1)])]
        self.assertFalse(self.replay([A,B,C],rounds)._anomaly_stop)

    def test_real_streak(self):
        rounds=[(1,[segment(A)]),(2,[segment(A)])]
        # v1.9.24: unknown HP + bench switches instead of immediately surrendering.
        bot = self.replay([A,B,C], rounds)
        self.assertNotEqual(getattr(bot, 'end_reason', None), 'anomaly_hp_unknown')
        self.assertFalse(bot._anomaly_stop)

    def test_unknown_and_death(self):
        fsm=f.BattleFSM(UID)
        fsm.state.hp[A]=50
        for maximum,expected in [(0,50),(100,0)]:
            with patch.object(f._SEER_BATTLE,'decode_use_skill_info',
                              return_value=dict(segments=[segment(A,0,maximum)])):
                fsm.on_frame('S',2505,b'')
            self.assertEqual(fsm.state.hp[A],expected)

    def test_stall(self):
        state=(None,0)
        for i in range(1,7):
            state=f._stall_sample(*state,i,(A,),(B,100,100,1))
        self.assertEqual(state[1],5)
        self.assertEqual(f._stall_sample(*state,6,(A,),(B,100,100,1)),state)
        for me,enemy,hp,mx in [(A,C,100,100),(C,B,100,100),(A,B,0,0),(A,B,60,100)]:
            self.assertEqual(f._stall_sample(*state,7,(me,),(enemy,hp,mx,1))[1],0)


if __name__ == '__main__':
    unittest.main()
