import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image
import gui
import transfer as tx
from picture import Picture
from team5_student1 import apply_frequency_offset
from waveforms import Profile, WIDTH, PATTERN, slice_qam, map_qam


class Profiles(unittest.TestCase):
    def test_constellations(self):
        for width in (2,4,6):
            bits = np.unpackbits(np.arange(2**width, dtype=np.uint8)[:,None], axis=1)[:,-width:].ravel()
            syms = map_qam(bits, width)
            self.assertAlmostEqual(np.mean(abs(syms)**2),1)
            np.testing.assert_array_equal(bits, slice_qam(syms,width))

    def test_all_profiles(self):
        for scheme in WIDTH:
            for rate in PATTERN:
                for baud in (50000,250000):
                    profile = Profile(scheme, rate, baud)
                    for mode in (0,1):
                        with self.subTest(profile=profile, mode=mode):
                            raw = tx.build_packet(tx.Type.IMAGE,1,2,42,0,64,bytes(range(256)),mode)
                            iq = tx.modulate_packet(raw,profile)
                            got = tx.inspect_frame(apply_frequency_offset(iq,10000,profile.fs),profile)
                            self.assertEqual(got.packet,raw)
                            self.assertFalse(got.error)

    def test_picture(self):
        for color in (False,True):
            pic = Picture(499,400,color)
            tiles = pic.split("myphoto.jpeg")
            with Image.open("myphoto.jpeg") as src:
                np.testing.assert_array_equal(pic.rebuild(tiles),src.convert("RGB" if color else "L"))
            self.assertEqual(pic.count,len(tiles))

    def test_peer_setup(self):
        pic = Picture(17,32,True)
        profile = Profile("64-QAM","3/4",150000)
        tiles = {i:bytes([i])*256 for i in range(pic.count)}
        a,b = socket.socketpair()
        with a,b,ThreadPoolExecutor(1) as pool:
            a.sendall(b"PLT2"+gui.SETUP.pack(pic.width,pic.height,pic.color,3,2,150000))
            link, shape = gui.peer_link(b,None)
            self.assertEqual((link.profile,shape),(profile,pic))
            future = pool.submit(tx.receive,link)
            tx.transmit(tx.SampleLink(a,profile=profile),tiles,{},1)
            self.assertEqual(future.result(),(tiles,{}))

    def test_software_link(self):
        tiles = {0:bytes(range(256)),1:bytes(256)}
        media = [("IMAGE",i,v) for i,v in tiles.items()]
        times = []
        for baud in (50000,100000):
            result = gui.compare(media,30,5000,None,Profile("16-QAM","2/3",baud),Picture(32,16))
            self.assertEqual([x["tiles"] for x in result],[2,2])
            times.append(result[1]["media_airtime_s"])
        self.assertAlmostEqual(times[0],2*times[1])
    def test_live_voice(self):
        import voice
        import base64
        data=dict(modulation="16-QAM",baud=100000,rate="2/3",coding=1,
                  snr=35,offset=5000,seq=0,pcm=base64.b64encode(bytes(range(256))).decode())
        r=voice.process(data)
        self.assertTrue(r["ok"])
        self.assertEqual(r["pcm"], data["pcm"])
        self.assertLess(r["ms"],32)
        self.assertTrue(voice.process(dict(data,modulation="BPSK",baud=50000))["overload"])
