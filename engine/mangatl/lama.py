"""LaMa's generator (advimman/lama, Apache-2.0), inference only, for the manga-tuned weights."""
import torch
import torch.nn as nn
import torch.nn.functional as F


class Fourier(nn.Module):
    def __init__(self, c):
        super().__init__()
        self.conv_layer = nn.Conv2d(2 * c, 2 * c, 1, bias=False)
        self.bn = nn.BatchNorm2d(2 * c)

    def forward(self, x):
        b, c, h, w = x.shape
        f = torch.fft.rfftn(x, dim=(-2, -1), norm="ortho")
        f = torch.stack((f.real, f.imag), 2).reshape(b, 2 * c, h, -1)
        f = F.relu(self.bn(self.conv_layer(f))).reshape(b, c, 2, h, -1)
        return torch.fft.irfftn(torch.complex(f[:, :, 0].contiguous(), f[:, :, 1].contiguous()), s=(h, w), dim=(-2, -1), norm="ortho")


class Spectral(nn.Module):
    def __init__(self, c):
        super().__init__()
        self.conv1 = nn.Sequential(nn.Conv2d(c, c // 2, 1, bias=False), nn.BatchNorm2d(c // 2), nn.ReLU())
        self.fu = Fourier(c // 2)
        self.conv2 = nn.Conv2d(c // 2, c, 1, bias=False)

    def forward(self, x):
        x = self.conv1(x)
        return self.conv2(x + self.fu(x))


class FFC(nn.Module):
    def __init__(self, i, o, k, s, p, gi, go):
        super().__init__()
        il, ig, ol, og = i - gi, gi, o - go, go
        conv = lambda a, b: nn.Conv2d(a, b, k, s, p, bias=False, padding_mode="reflect")
        self.convl2l = conv(il, ol) if il and ol else None
        self.convl2g = conv(il, og) if il and og else None
        self.convg2l = conv(ig, ol) if ig and ol else None
        self.convg2g = Spectral(ig) if ig and og else None

    def forward(self, l, g):
        ol = self.convl2l(l) + (self.convg2l(g) if self.convg2l is not None else 0)
        og = None
        if self.convl2g is not None:
            og = self.convl2g(l) + (self.convg2g(g) if self.convg2g is not None else 0)
        return ol, og


class Unit(nn.Module):
    def __init__(self, i, o, k, s, p, gi=0, go=0):
        super().__init__()
        self.ffc = FFC(i, o, k, s, p, gi, go)
        self.bn_l = nn.BatchNorm2d(o - go)
        self.bn_g = nn.BatchNorm2d(go) if go else None

    def forward(self, l, g=None):
        l, g = self.ffc(l, g)
        return F.relu(self.bn_l(l)), F.relu(self.bn_g(g)) if g is not None else None


class Block(nn.Module):
    def __init__(self, c, g):
        super().__init__()
        self.conv1, self.conv2 = Unit(c, c, 3, 1, 1, g, g), Unit(c, c, 3, 1, 1, g, g)

    def forward(self, l, g):
        a, b = self.conv2(*self.conv1(l, g))
        return l + a, g + b


class Generator(nn.Module):
    """Layer numbers match the published weights."""

    def __init__(self):
        super().__init__()
        m = {1: Unit(4, 64, 7, 1, 0), 2: Unit(64, 128, 3, 2, 1), 3: Unit(128, 256, 3, 2, 1), 4: Unit(256, 512, 3, 2, 1, 0, 384)}
        m |= {n: Block(512, 384) for n in range(5, 23)}
        for n, c in ((24, 512), (27, 256), (30, 128)):
            m[n], m[n + 1] = nn.ConvTranspose2d(c, c // 2, 3, 2, 1, 1), nn.BatchNorm2d(c // 2)
        m[34] = nn.Conv2d(64, 3, 7)
        self.model = nn.ModuleDict({str(k): v for k, v in m.items()})

    def forward(self, image, mask):
        m = self.model
        x, g = m["1"](F.pad(torch.cat((image * (1 - mask), mask), 1), (3,) * 4, "reflect"))
        for n in range(2, 5):
            x, g = m[str(n)](x, g)
        for n in range(5, 23):
            x, g = m[str(n)](x, g)
        x = torch.cat((x, g), 1)
        for n in (24, 27, 30):
            x = F.relu(m[str(n + 1)](m[str(n)](x)))
        y = torch.sigmoid(m["34"](F.pad(x, (3,) * 4, "reflect")))
        return y * mask + image * (1 - mask)


def load(path) -> Generator:
    from safetensors.torch import load_file
    with torch.device("meta"):
        g = Generator()
    g.load_state_dict(load_file(str(path)), strict=True, assign=True)
    return g.eval()
