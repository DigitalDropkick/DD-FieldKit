"""Render private SSH installers outside the checkout using reviewed tailnet addresses."""
import argparse
import ipaddress
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
ROLES = ('live', 'ubuntu', 'acer', 'iphone')


def render(dest, addresses):
    ips = [ipaddress.IPv4Address(ip) for ip in addresses]
    if len(set(ips)) != 4 or not all(ip in ipaddress.ip_network('100.64.0.0/10') for ip in ips):
        raise ValueError('Expected four distinct Tailscale IPv4 addresses.')
    dest = dest.resolve()
    if dest.is_relative_to(SOURCE.parents[2]):
        raise ValueError('Choose a new directory outside the checkout.')
    dest.mkdir(mode=0o700)
    for path in SOURCE.iterdir():
        if path.suffix not in ('.py', '.md') or path.name in ('render.py', 'test_live.py'):
            continue
        text = path.read_text()
        for name, ip in zip(ROLES, ips):
            text = text.replace('@'+name.upper()+'_IP@', str(ip))
        (dest/path.name).write_text(text)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    for name in ROLES:
        parser.add_argument('--'+name, required=True)
    args = parser.parse_args()
    render(args.destination, [getattr(args, name) for name in ROLES])
