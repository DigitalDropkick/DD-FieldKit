# Runtime preparer source

The runnable, single-file runtime preparer is
`Fieldstation/tools/prepare_container_runtime.py`. This directory preserves its
two development inputs and the focused tests used for the existing preparation.

- `prepare_template.py` contains the host-side Docker preparation, image recipe,
  image-local user setup, cleanup, and runtime-record publishing code. Its
  `__PROBE_SOURCE__` placeholder makes it an assembly input, not a runnable script.
- `runtime_probe.py` is the container-side check of the pinned QEMU/libvirt/TPM
  stack, KVM/SMM, the private libvirt session, and disposable TPM persistence.
- `test_prepare_runtime.py` tests the canonical assembled preparer.
- `test_runtime_probe.py` tests the protocol and version-validation code directly.

## Verify the preserved source

Run these commands from the repository root:

```bash
python3 tools/assemble_runtime_preparer.py --check
python3 -m unittest discover -s development/runtime -p 'test_*.py' -v
```

The assembly check does not start Docker or execute the template/probe. It
requires exactly one placeholder, verifies the raw string preserves the probe
text, and compares the resulting bytes with the canonical preparer. The
preserved runtime preparer has its own `0.3.0-runtime.1` version; the install-kit
release is `0.3.1`. The kit hotfix did not change that runtime recipe.

## Make a deliberate runtime change

Edit the template or probe here, then assemble and test:

```bash
python3 tools/assemble_runtime_preparer.py --write
python3 -m unittest discover -s development/runtime -p 'test_*.py' -v
python3 tools/assemble_runtime_preparer.py --check
```

The explicit `--write` replaces only the canonical preparer after validating the
assembled Python syntax and embedded literal. The inputs must use UTF-8/LF; the
probe must end with a newline and cannot contain triple single quotes because
the preserved assembly uses that raw-string delimiter. An unsupported input
fails before writing.

Review changes to the canonical script before rebuilding the install ZIP. The
release builder recomputes the archive manifest without modifying the checked-in
`Fieldstation/MANIFEST.sha256`. A deliberate release change must also update that
tracked manifest and its validation record before declaring a new tested release.

## What these tests establish

The unit tests verify parsing, version requirements, cleanup ownership, and
failure handling. They do not replace actual KVM, SMM, libvirt guest startup, USB
filesystem, AppArmor, or TPM compatibility checks on a host. Running the canonical
preparer on a suitable Linux host is a separate operation that builds an image,
runs its disposable probes, and writes that host's private runtime record.

The Ubuntu base image is pinned by digest. The image recipe still installs
distribution packages through APT, so a later image build depends on package
availability and security updates. Reproducing the source ZIP and assembled
script byte-for-byte does not promise a future Docker image will have the same
image ID. Keep an existing prepared image and its matching local runtime record
when recovering that host; neither is source material for Git.
