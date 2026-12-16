"""Raw image planes in independently checked 16 x 16 packets."""
from dataclasses import dataclass
from PIL import Image
import numpy as np


@dataclass(frozen=True)
class Picture:
    width: int = 128
    height: int = 128
    color: bool = False

    def __post_init__(self):
        if not (1 <= self.width <= 512 and 1 <= self.height <= 512 and self.color in (0,1)):
            raise ValueError("Image dimensions must be between 1 and 512 pixels")

    @property
    def shape(self):
        return (3 if self.color else 1, (self.height+15)//16, (self.width+15)//16)

    @property
    def count(self):
        planes, rows, cols = self.shape
        return planes*rows*cols

    def split(self, path):
        planes, rows, cols = self.shape
        with Image.open(path) as im:
            if im.size != (self.width, self.height):
                raise ValueError("Image dimensions disagree with the selected resolution")
            rgb = np.asarray(im.convert("RGB" if self.color else "L"))
        array = np.full((rows*16, cols*16, planes),128,np.uint8)
        array[:self.height,:self.width] = rgb.reshape(self.height,self.width,planes)
        blocks = array.reshape(rows,16,cols,16,planes).transpose(0,2,4,1,3)
        return {i: tile.tobytes() for i,tile in enumerate(blocks.reshape(-1,256))}

    def rebuild(self, tiles):
        planes, rows, cols = self.shape
        blocks = np.full((self.count,256),128,np.uint8)
        for i, tile in tiles.items():
            blocks[i] = np.frombuffer(tile, np.uint8)
        data = blocks.reshape(rows,cols,planes,16,16).transpose(0,3,1,4,2)
        pixels = data.reshape(rows*16,cols*16,planes)[:self.height,:self.width]
        return Image.fromarray(pixels if self.color else pixels[:,:,0])
