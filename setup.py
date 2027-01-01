#
# ebookmaker distribution
#
#!/usr/bin/env python

from setuptools import setup

VERSION = '0.14.11'

if __name__ == "__main__":
 
    setup (
        name = 'ebookmaker',
        version = VERSION,

        packages = [
            'ebookmaker',
            'ebookmaker.parsers',
            'ebookmaker.writers',
            'ebookmaker.packagers',

            'ebookmaker.mydocutils',
            'ebookmaker.mydocutils.parsers',
            'ebookmaker.mydocutils.transforms',
            'ebookmaker.mydocutils.writers',

            'ebookmaker.mydocutils.gutenberg',
            'ebookmaker.mydocutils.gutenberg.parsers',
            'ebookmaker.mydocutils.gutenberg.transforms',
        ],

        scripts = [
            'scripts/ebookmaker',
            'scripts/rhyme_compiler',
        ],

        install_requires = [
            'pillow>=8.3.2',
            'cssutils',
            'docutils>=0.18.1',
            'lxml',
            'roman',
            'requests',
            'six>=1.4.1',
            'psycopg2-binary',
            'libgutenberg[covers]>=0.11.7',
            'cchardet==2.2.0a2',
            'magika>=1.0.2,<2',
            'beautifulsoup4',
            'html5lib',
            'sqlalchemy<2.1',
        ],
    
        package_data = {
            'ebookmaker.parsers': ['broken.png', 'txt2all.css'],
            'ebookmaker.writers': ['cover.jpg'],
            'ebookmaker.mydocutils.parsers': ['*.rst'],
            'ebookmaker.mydocutils.writers': ['*.css'],
            'ebookmaker.mydocutils.gutenberg.parsers': ['*.rst'],
        },

        data_files = [
            ('', ['CHANGES', 'README.md']),
        ],

        # metadata for upload to PyPI

        author = "Marcello Perathoner",
        maintainer = "Eric Hellman",
        maintainer_email = "eric@hellman.net",
        description = "The Project Gutenberg tool to generate EPUBs and other ebook formats.",
        long_description = open ('README.md', encoding='utf-8').read (),
        long_description_content_type = 'text/markdown',
        license = "GPL-3.0-or-later",
        keywords = "ebook epub kindle pdf rst reST reStructuredText project gutenberg format conversion",
        url = "https://github.com/gutenbergtools/ebookmaker/",

        classifiers = [
            "Topic :: Text Processing",
            "Environment :: Console",
            "Operating System :: OS Independent",
            "Intended Audience :: Other Audience",
            "Programming Language :: Python",
            "Programming Language :: Python :: 3.9",
            "Programming Language :: Python :: 3.10",
            "Programming Language :: Python :: 3.11",
            "Programming Language :: Python :: 3.12",
       ],

        platforms = 'OS-independent'
    )
