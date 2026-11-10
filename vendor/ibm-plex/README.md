# IBM Plex fonts

The typefaces every PDF brief is set in. They are packed into each PDF, so a brief looks the same on any computer and nothing loads from the internet.

- **Source.** The npm packages `@fontsource/ibm-plex-sans`, `@fontsource/ibm-plex-sans-condensed` and `@fontsource/ibm-plex-mono`, which repackage IBM's fonts from https://github.com/IBM/plex. The six files here are byte-for-byte copies of the same-named files in each package's `files/` folder.
- **Version.** 5.1.1 of each package.
- **License.** SIL Open Font License 1.1, in [LICENSE](LICENSE). It allows using, embedding and shipping the fonts with software that is sold. It does not allow selling the fonts by themselves, and a changed version of the fonts must keep this license and drop the name "Plex".
- **What's here.** Latin characters only: Plex Sans 400, 500 and 600, Plex Sans Condensed 600, Plex Mono 400 and 500.
- **Used by.** `agents/pre-meeting/brief.html`, through `{{file: vendor/ibm-plex/...}}`.
