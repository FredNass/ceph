.. _cephfs-immutable:

Immutable Files and Directories
===============================

A file or a directory of CephFS can be made *immutable*, as ``chattr +i``
does on a local file system. Until the flag is cleared:

* an immutable file cannot be written, truncated, removed, renamed or linked
  to, and its attributes and extended attributes cannot be changed;
* no entry can be added to, removed from or renamed in an immutable directory,
  which cannot be removed, renamed or changed either.

These operations fail with ``EPERM`` for every user, ``root`` included. The
file can still be read, and the directory listed.

The flag applies to the inode that it is set on: the files and directories of
an immutable directory are not immutable, and their content and attributes can
change. Snapshots of an immutable directory can be created and removed.

Setting and clearing the flag
-----------------------------

With ``ceph-fuse``, use ``chattr`` and ``lsattr``::

  chattr +i /some/file
  lsattr /some/file
  chattr -i /some/file

Every client, whatever its version, can use the ``ceph.immutable`` virtual
extended attribute instead, which the Metadata Server implements. This is the
way to change the flag with a kernel client that does not support ``chattr``::

  setfattr -n ceph.immutable -v 1 /some/file
  getfattr -n ceph.immutable /some/file
  setfattr -n ceph.immutable -v 0 /some/file

Removing the attribute (``setfattr -x``) clears the flag as well.

Only ``root`` (uid 0) can change the flag, with a client whose capabilities
have the ``p`` flag in addition to ``rw``, and that ``root_squash`` does not
apply to. See :ref:`CephFS Client Capabilities - Layout and Quota restriction
(the 'p' flag)<cephfs-layout-and-quota-restriction>`.

.. note:: The uid is all that the Metadata Server knows about the caller. The
   ``CAP_LINUX_IMMUTABLE`` capability that ``chattr`` requires is checked by
   the kernel of the client, and not when the extended attribute is set. Do
   not give the ``p`` flag to the clients whose ``root`` user must not be able
   to change the flag, such as the ones that containers use.

The flag can be set on regular files and on directories.

Clients and enforcement
-----------------------

The Metadata Server enforces the flag: it refuses the requests that change an
immutable inode, and does not issue to clients the capabilities that would let
them write to it, or change it on their own. This does not depend on the
version of the client.

To set the flag, the Metadata Server first has every client write back what it
buffered for the file. A client that had the file open for writing before the
flag was set cannot write to it afterwards:

* a client that knows about the flag fails the write with ``EPERM``. This is
  stricter than on local file systems, where a file that is already open can
  still be written to;
* a client that does not know about the flag waits for the capability to
  write until the flag is cleared. A signal interrupts this wait with the
  kernel client, and does not with ``ceph-fuse``.

A kernel client that does not know about the flag, and that removes files
without waiting for the Metadata Server (the ``nowsync`` mount option), reports
that removing an immutable file succeeded. The Metadata Server refuses it, the
client logs the failure and the file is still there.

Limitations
-----------

* The flag protects against the mistakes of users and applications, ``root``
  included. It is not a WORM implementation: whoever can change the flag can
  clear it, and the OSDs do not know about it. A client can read and write the
  objects of the data pools that its OSD capabilities give it access to,
  without going through the file system.
* A directory or a subvolume that holds immutable files or directories cannot
  be removed until their flag is cleared.
* The flag is not inherited from the parent directory, cannot be set
  recursively, and is not copied by ``cephfs-mirror``.
* The append-only flag (``chattr +a``) is not implemented.
